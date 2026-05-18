from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import Room, Message, MessageRead, FriendRequest

User = get_user_model()


class UserMiniSerializer(serializers.ModelSerializer):
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name',
                  'avatar_url', 'is_online', 'last_seen']

    def get_avatar_url(self, obj):
        request = self.context.get('request')
        if obj.avatar and request:
            return request.build_absolute_uri(obj.avatar.url)
        return None


class FriendRequestSerializer(serializers.ModelSerializer):
    sender = UserMiniSerializer(read_only=True)

    class Meta:
        model = FriendRequest
        fields = ['id', 'sender', 'status', 'created_at']


class MessageSerializer(serializers.ModelSerializer):
    sender    = UserMiniSerializer(read_only=True)
    image_url = serializers.SerializerMethodField()
    read_by   = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ['id', 'room', 'sender', 'content', 'image',
                  'image_url', 'created_at', 'is_deleted', 'read_by']
        extra_kwargs = {'image': {'write_only': True}}

    def get_image_url(self, obj):
        request = self.context.get('request')
        if obj.image and request:
            return request.build_absolute_uri(obj.image.url)
        return None

    def get_read_by(self, obj):
        return list(obj.reads.values_list('user_id', flat=True))


class RoomSerializer(serializers.ModelSerializer):
    members        = UserMiniSerializer(many=True, read_only=True)
    last_message   = serializers.SerializerMethodField()
    unread_count   = serializers.SerializerMethodField()
    display_name   = serializers.SerializerMethodField()
    display_avatar = serializers.SerializerMethodField()

    class Meta:
        model = Room
        fields = ['id', 'name', 'room_type', 'members', 'created_at',
                  'last_message', 'unread_count', 'display_name', 'display_avatar']

    def get_last_message(self, obj):
        msg = obj.last_message
        if msg:
            return {
                'content': msg.content if not msg.is_deleted else '🚫 Message supprimé',
                'sender_username': msg.sender.username,
                'created_at': msg.created_at.isoformat(),
                'image': bool(msg.image),
            }
        return None

    def get_unread_count(self, obj):
        request = self.context.get('request')
        if not request:
            return 0
        user = request.user
        read_ids = MessageRead.objects.filter(
            user=user, message__room=obj
        ).values_list('message_id', flat=True)
        return obj.messages.exclude(sender=user).exclude(id__in=read_ids).count()

    def get_display_name(self, obj):
        request = self.context.get('request')
        if obj.room_type == 'private' and request:
            other = obj.get_other_member(request.user)
            if other:
                return other.get_full_name() or other.username
        return obj.name

    def get_display_avatar(self, obj):
        request = self.context.get('request')
        if obj.room_type == 'private' and request:
            other = obj.get_other_member(request.user)
            if other and other.avatar:
                return request.build_absolute_uri(other.avatar.url)
        if obj.avatar and request:
            return request.build_absolute_uri(obj.avatar.url)
        return None