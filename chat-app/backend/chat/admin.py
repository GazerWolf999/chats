from django.contrib import admin
from .models import Room, Message, MessageRead

@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'room_type', 'created_at']
    filter_horizontal = ['members']

@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ['id', 'room', 'sender', 'content', 'created_at', 'is_deleted']

admin.site.register(MessageRead)