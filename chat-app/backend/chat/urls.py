from django.urls import path
from .views import (
    RoomListView, CreatePrivateRoomView, CreateGroupRoomView,
    MessageListView, SendImageMessageView,
    SendFriendRequestView, RespondFriendRequestView,
    PendingFriendRequestsView, FriendsListView,
)

urlpatterns = [
    path('rooms/', RoomListView.as_view()),
    path('rooms/private/', CreatePrivateRoomView.as_view()),
    path('rooms/group/', CreateGroupRoomView.as_view()),
    path('rooms/<int:room_id>/messages/', MessageListView.as_view()),
    path('rooms/<int:room_id>/send-image/', SendImageMessageView.as_view()),

    path('friends/', FriendsListView.as_view()),
    path('friends/send/', SendFriendRequestView.as_view()),
    path('friends/pending/', PendingFriendRequestsView.as_view()),
    path('friends/<int:pk>/respond/', RespondFriendRequestView.as_view()),
]