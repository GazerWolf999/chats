from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()


class FriendRequest(models.Model):
    STATUS_CHOICES = [
        ('pending',  'En attente'),
        ('accepted', 'Acceptée'),
        ('declined', 'Refusée'),
    ]
    sender    = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_requests')
    receiver  = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_requests')
    status    = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('sender', 'receiver')

    def __str__(self):
        return f"{self.sender} → {self.receiver} ({self.status})"


class Room(models.Model):
    ROOM_TYPES = [('private', 'Privé'), ('group', 'Groupe')]
    name      = models.CharField(max_length=100, blank=True)
    room_type = models.CharField(max_length=10, choices=ROOM_TYPES, default='private')
    members   = models.ManyToManyField(User, related_name='rooms')
    created_at = models.DateTimeField(auto_now_add=True)
    avatar    = models.ImageField(upload_to='room_avatars/', null=True, blank=True)

    def __str__(self):
        return self.name or f"Room {self.id}"

    def get_other_member(self, user):
        return self.members.exclude(id=user.id).first()

    @property
    def last_message(self):
        return self.messages.order_by('-created_at').first()


class Message(models.Model):
    room       = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='messages')
    sender     = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_messages')
    content    = models.TextField(blank=True)
    image      = models.ImageField(upload_to='message_images/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.sender.username}: {self.content[:50]}"


class MessageRead(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name='reads')
    user    = models.ForeignKey(User, on_delete=models.CASCADE)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('message', 'user')