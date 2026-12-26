from drf_spectacular.utils import extend_schema, extend_schema_view

from core.schema import VALIDATION_ERROR, error, query

from .serializers import ChatRoomSerializer, CreateChatRoomSerializer

my_room = extend_schema_view(
    get=extend_schema(
        summary="Get the user's active support chat",
        responses={200: ChatRoomSerializer, 404: error("No active chat room.")},
    ),
    post=extend_schema(
        summary="Open a support chat",
        description="Messages are then exchanged over the chat WebSocket.",
        request=CreateChatRoomSerializer,
        responses={201: ChatRoomSerializer, 400: VALIDATION_ERROR},
    ),
)

room_messages = extend_schema_view(
    get=extend_schema(
        summary="List a chat room's messages",
        description="Also marks the other party's messages as read.",
    )
)

admin_rooms = extend_schema_view(
    get=extend_schema(
        summary="List all chat rooms (staff and agents)",
        parameters=[query("status", "Filter by room status.")],
    )
)
