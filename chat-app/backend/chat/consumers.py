import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.utils import timezone
from django.contrib.auth import get_user_model

User = get_user_model()


class ChatConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.room_id = self.scope['url_route']['kwargs']['room_id']
        self.room_group_name = f'chat_{self.room_id}'
        self.user = self.scope['user']

        if not self.user or not self.user.is_authenticated:
            await self.close()
            return

        has_access = await self.check_room_access()
        if not has_access:
            await self.close()
            return

        await self.channel_layer.group_add(self.room_group_name, self.channel_name)

        self.user_group_name = f'user_{self.user.id}'
        await self.channel_layer.group_add(self.user_group_name, self.channel_name)

        await self.accept()

        await self.set_user_online(True)

        # Notifier uniquement les amis que cet utilisateur est en ligne
        friend_ids = await self.get_friend_ids()
        for friend_id in friend_ids:
            await self.channel_layer.group_send(
                f'user_{friend_id}',
                {
                    'type': 'user_status',
                    'user_id': self.user.id,
                    'is_online': True
                }
            )

    async def disconnect(self, close_code):
        if hasattr(self, 'room_group_name'):
            await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

        if hasattr(self, 'user_group_name'):
            await self.channel_layer.group_discard(self.user_group_name, self.channel_name)

        if hasattr(self, 'user') and self.user.is_authenticated:
            await self.set_user_online(False)

            # Notifier uniquement les amis que cet utilisateur est hors ligne
            friend_ids = await self.get_friend_ids()
            for friend_id in friend_ids:
                await self.channel_layer.group_send(
                    f'user_{friend_id}',
                    {
                        'type': 'user_status',
                        'user_id': self.user.id,
                        'is_online': False
                    }
                )

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            msg_type = data.get('type', 'message')

            if msg_type == 'message':
                await self.handle_message(data)
            elif msg_type == 'typing':
                await self.handle_typing(data)
            elif msg_type == 'read':
                await self.handle_read(data)
            elif msg_type == 'delete':
                await self.handle_delete(data)
        except Exception as e:
            await self.send(text_data=json.dumps({'error': str(e)}))

    async def handle_message(self, data):
        content = data.get('content', '').strip()
        if not content:
            return

        message = await self.save_message(content)
        if not message:
            return

        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'chat_message',
                'message': {
                    'id': message['id'],
                    'content': message['content'],
                    'sender': message['sender'],
                    'created_at': message['created_at'],
                    'room': int(self.room_id),
                    'read_by': [],
                    'is_deleted': False,
                }
            }
        )

    async def handle_typing(self, data):
        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'typing_indicator',
                'user_id': self.user.id,
                'username': self.user.username,
                'is_typing': data.get('is_typing', False),
            }
        )

    async def handle_read(self, data):
        message_id = data.get('message_id')
        if not message_id:
            return
        await self.mark_message_read(message_id)
        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'message_read',
                'message_id': message_id,
                'user_id': self.user.id,
            }
        )

    async def handle_delete(self, data):
        message_id = data.get('message_id')
        if not message_id:
            return
        success = await self.delete_message(message_id)
        if success:
            await self.channel_layer.group_send(
                self.room_group_name,
                {'type': 'message_deleted', 'message_id': message_id}
            )

    async def chat_message(self, event):
        await self.send(text_data=json.dumps({
            'type': 'message',
            **event['message']
        }))

    async def typing_indicator(self, event):
        if event['user_id'] != self.user.id:
            await self.send(text_data=json.dumps({
                'type': 'typing',
                'user_id': event['user_id'],
                'username': event['username'],
                'is_typing': event['is_typing'],
            }))

    async def message_read(self, event):
        await self.send(text_data=json.dumps({
            'type': 'read',
            'message_id': event['message_id'],
            'user_id': event['user_id'],
        }))

    async def message_deleted(self, event):
        await self.send(text_data=json.dumps({
            'type': 'deleted',
            'message_id': event['message_id'],
        }))

    async def user_status(self, event):
        # Vérifier que c'est bien un ami avant d'envoyer le statut
        is_friend = await self.are_friends(event['user_id'])
        if is_friend or event['user_id'] == self.user.id:
            await self.send(text_data=json.dumps({
                'type': 'status',
                'user_id': event['user_id'],
                'is_online': event['is_online'],
            }))

    async def friend_request_received(self, event):
        await self.send(text_data=json.dumps({
            'type': 'friend_request',
            'request_id': event['request_id'],
            'sender': event['sender'],
        }))

    @database_sync_to_async
    def check_room_access(self):
        from chat.models import Room
        try:
            room = Room.objects.get(id=self.room_id)
            return room.members.filter(id=self.user.id).exists()
        except Room.DoesNotExist:
            return False

    @database_sync_to_async
    def get_friend_ids(self):
        from chat.models import FriendRequest
        from django.db import models as django_models
        accepted = FriendRequest.objects.filter(
            status='accepted'
        ).filter(
            django_models.Q(sender=self.user) | django_models.Q(receiver=self.user)
        )
        friend_ids = []
        for fr in accepted:
            if fr.sender_id == self.user.id:
                friend_ids.append(fr.receiver_id)
            else:
                friend_ids.append(fr.sender_id)
        return friend_ids

    @database_sync_to_async
    def are_friends(self, other_user_id):
        from chat.models import FriendRequest
        from django.db import models as django_models
        return FriendRequest.objects.filter(
            status='accepted'
        ).filter(
            django_models.Q(sender=self.user, receiver_id=other_user_id) |
            django_models.Q(sender_id=other_user_id, receiver=self.user)
        ).exists()

    @database_sync_to_async
    def save_message(self, content):
        from chat.models import Room, Message
        try:
            room = Room.objects.get(id=self.room_id)
            msg = Message.objects.create(room=room, sender=self.user, content=content)
            return {
                'id': msg.id,
                'content': msg.content,
                'created_at': msg.created_at.isoformat(),
                'sender': {
                    'id': self.user.id,
                    'username': self.user.username,
                    'first_name': self.user.first_name,
                    'last_name': self.user.last_name,
                    'is_online': self.user.is_online,
                    'avatar_url': None,
                }
            }
        except Exception:
            return None

    @database_sync_to_async
    def mark_message_read(self, message_id):
        from chat.models import Message, MessageRead
        try:
            msg = Message.objects.get(id=message_id)
            MessageRead.objects.get_or_create(message=msg, user=self.user)
        except Message.DoesNotExist:
            pass

    @database_sync_to_async
    def delete_message(self, message_id):
        from chat.models import Message
        try:
            msg = Message.objects.get(id=message_id, sender=self.user)
            msg.is_deleted = True
            msg.content = ''
            msg.save()
            return True
        except Message.DoesNotExist:
            return False

    @database_sync_to_async
    def set_user_online(self, status):
        User.objects.filter(id=self.user.id).update(
            is_online=status,
            last_seen=timezone.now()
        )


class NotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.user = self.scope['user']
        if not self.user or not self.user.is_authenticated:
            await self.close()
            return

        self.user_group_name = f'user_{self.user.id}'
        await self.channel_layer.group_add(self.user_group_name, self.channel_name)
        await self.accept()

        # Envoyer le statut en ligne de tous les amis au moment de la connexion
        await self.send_friends_status()

    async def disconnect(self, close_code):
        if hasattr(self, 'user_group_name'):
            await self.channel_layer.group_discard(self.user_group_name, self.channel_name)

    async def send_friends_status(self):
        friends = await self.get_friends_with_status()
        for friend in friends:
            await self.send(text_data=json.dumps({
                'type': 'status',
                'user_id': friend['id'],
                'is_online': friend['is_online'],
            }))

    async def friend_request_received(self, event):
        await self.send(text_data=json.dumps({
            'type': 'friend_request',
            'request_id': event['request_id'],
            'sender_id': event['sender']['id'],
            'sender_username': event['sender']['username'],
            'sender_name': event['sender']['first_name'] or event['sender']['username'],
            'sender_avatar': event['sender']['avatar_url'],
        }))

    async def friend_accepted(self, event):
        await self.send(text_data=json.dumps({
            'type': 'friend_accepted',
            'room': event['room'],
            'request_id': event['request_id'],
            'receiver_name': event['receiver_name'],
        }))

    async def friend_declined(self, event):
        await self.send(text_data=json.dumps({
            'type': 'friend_declined',
            'request_id': event['request_id'],
            'receiver_username': event['receiver_username'],
        }))

    async def user_status(self, event):
        # Dans NotificationConsumer, on vérifie aussi que c'est un ami
        is_friend = await self.are_friends(event['user_id'])
        if is_friend:
            await self.send(text_data=json.dumps({
                'type': 'status',
                'user_id': event['user_id'],
                'is_online': event['is_online'],
            }))

    @database_sync_to_async
    def get_friends_with_status(self):
        from chat.models import FriendRequest
        from django.db import models as django_models
        accepted = FriendRequest.objects.filter(
            status='accepted'
        ).filter(
            django_models.Q(sender=self.user) | django_models.Q(receiver=self.user)
        ).select_related('sender', 'receiver')

        friends = []
        for fr in accepted:
            friend = fr.receiver if fr.sender_id == self.user.id else fr.sender
            friends.append({
                'id': friend.id,
                'is_online': friend.is_online,
            })
        return friends

    @database_sync_to_async
    def are_friends(self, other_user_id):
        from chat.models import FriendRequest
        from django.db import models as django_models
        return FriendRequest.objects.filter(
            status='accepted'
        ).filter(
            django_models.Q(sender=self.user, receiver_id=other_user_id) |
            django_models.Q(sender_id=other_user_id, receiver=self.user)
        ).exists()