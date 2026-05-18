from rest_framework import generics, status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from django.contrib.auth import get_user_model
from django.db import models

from .models import Room, Message, MessageRead, FriendRequest
from .serializers import (
    RoomSerializer, MessageSerializer,
    FriendRequestSerializer, UserMiniSerializer
)

User = get_user_model()


class RoomListView(generics.ListAPIView):
    serializer_class = RoomSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Room.objects.filter(members=self.request.user).prefetch_related('members', 'messages')

    def get_serializer_context(self):
        return {'request': self.request}


class CreatePrivateRoomView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        user_id = request.data.get('user_id')
        if not user_id:
            return Response({'error': 'user_id requis'}, status=400)
        try:
            other = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({'error': 'Utilisateur introuvable'}, status=404)

        is_friend = FriendRequest.objects.filter(
            status='accepted'
        ).filter(
            models.Q(sender=request.user, receiver=other) |
            models.Q(sender=other, receiver=request.user)
        ).exists()
        if not is_friend:
            return Response({'error': 'Vous devez être amis pour discuter'}, status=403)

        existing = Room.objects.filter(
            room_type='private', members=request.user
        ).filter(members=other).first()
        if existing:
            return Response(RoomSerializer(existing, context={'request': request}).data)

        room = Room.objects.create(room_type='private')
        room.members.add(request.user, other)
        return Response(
            RoomSerializer(room, context={'request': request}).data,
            status=status.HTTP_201_CREATED
        )


class CreateGroupRoomView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        name = request.data.get('name', '').strip()
        member_ids = request.data.getlist('member_ids')
        if not name:
            return Response({'error': 'Nom requis'}, status=400)
        room = Room.objects.create(name=name, room_type='group')
        members = User.objects.filter(id__in=member_ids)
        room.members.add(request.user, *members)
        if 'avatar' in request.FILES:
            room.avatar = request.FILES['avatar']
            room.save()
        return Response(
            RoomSerializer(room, context={'request': request}).data,
            status=status.HTTP_201_CREATED
        )


class MessageListView(generics.ListAPIView):
    serializer_class = MessageSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        room_id = self.kwargs['room_id']
        return Message.objects.filter(
            room_id=room_id, room__members=self.request.user
        ).select_related('sender').prefetch_related('reads')

    def get_serializer_context(self):
        return {'request': self.request}


class SendImageMessageView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_id):
        try:
            room = Room.objects.get(id=room_id, members=request.user)
        except Room.DoesNotExist:
            return Response({'error': 'Room introuvable'}, status=404)
        msg = Message.objects.create(
            room=room,
            sender=request.user,
            content=request.data.get('content', ''),
            image=request.FILES.get('image')
        )
        return Response(
            MessageSerializer(msg, context={'request': request}).data,
            status=status.HTTP_201_CREATED
        )


# ─── Friend Requests ──────────────────────────────────────────────────────────

class SendFriendRequestView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        email = request.data.get('email', '').strip().lower()
        if not email:
            return Response({'error': 'email requis'}, status=400)

        try:
            receiver = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            return Response({'error': 'Aucun compte associé à cet email'}, status=404)

        if receiver == request.user:
            return Response({'error': 'Vous ne pouvez pas vous inviter vous-même'}, status=400)

        # Déjà amis ?
        already = FriendRequest.objects.filter(
            status='accepted'
        ).filter(
            models.Q(sender=request.user, receiver=receiver) |
            models.Q(sender=receiver, receiver=request.user)
        ).exists()
        if already:
            return Response({'error': 'Déjà amis'}, status=400)

        # Invitation déjà en attente ?
        existing = FriendRequest.objects.filter(
            sender=request.user, receiver=receiver
        ).first()
        if existing:
            if existing.status == 'pending':
                return Response({'error': 'Invitation déjà envoyée'}, status=400)
            existing.status = 'pending'
            existing.save()
            _notify_friend_request(existing, request)
            return Response({'message': 'Invitation renvoyée'})

        fr = FriendRequest.objects.create(sender=request.user, receiver=receiver)
        _notify_friend_request(fr, request)

        return Response(
            {'message': f'Invitation envoyée à {receiver.username}'},
            status=status.HTTP_201_CREATED
        )


def _notify_friend_request(fr, request):
    """
    Envoie une notification WebSocket au receiver.
    Complètement silencieux si quoi que ce soit échoue.
    """
    try:
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync

        channel_layer = get_channel_layer()
        if channel_layer is None:
            return

        sender = fr.sender

        avatar_url = None
        try:
            if sender.avatar and hasattr(sender.avatar, 'url'):
                avatar_url = request.build_absolute_uri(sender.avatar.url)
        except Exception:
            pass

        payload = {
            'type': 'friend_request_received',
            'request_id': fr.id,
            'sender': {
                'id': sender.id,
                'username': sender.username,
                'first_name': sender.first_name or '',
                'last_name': sender.last_name or '',
                'avatar_url': avatar_url,
            },
        }

        async_to_sync(channel_layer.group_send)(
            f'user_{fr.receiver_id}',
            payload
        )

    except Exception as e:
        # On logge mais on ne laisse JAMAIS cette fonction faire crasher la vue
        print(f'[WS notify error - non bloquant] {e}')


class PendingFriendRequestsView(generics.ListAPIView):
    serializer_class = FriendRequestSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return FriendRequest.objects.filter(
            receiver=self.request.user, status='pending'
        ).select_related('sender').order_by('-created_at')


class RespondFriendRequestView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        try:
            fr = FriendRequest.objects.get(pk=pk, receiver=request.user, status='pending')
        except FriendRequest.DoesNotExist:
            return Response({'error': 'Invitation introuvable'}, status=404)

        action = request.data.get('action')
        if action == 'accept':
            fr.status = 'accepted'
            fr.save()
            room = Room.objects.create(room_type='private')
            room.members.add(fr.sender, fr.receiver)
            return Response({
                'message': 'Invitation acceptée',
                'room': RoomSerializer(room, context={'request': request}).data
            })
        elif action == 'decline':
            fr.status = 'declined'
            fr.save()
            return Response({'message': 'Invitation refusée'})

        return Response({'error': 'Action invalide (accept ou decline)'}, status=400)


class FriendsListView(generics.ListAPIView):
    serializer_class = UserMiniSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        accepted = FriendRequest.objects.filter(
            status='accepted'
        ).filter(models.Q(sender=user) | models.Q(receiver=user))
        friend_ids = set()
        for fr in accepted:
            friend_ids.add(fr.receiver_id if fr.sender == user else fr.sender_id)
        return User.objects.filter(id__in=friend_ids)

    def get_serializer_context(self):
        return {'request': self.request}