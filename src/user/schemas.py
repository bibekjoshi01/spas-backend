from rest_framework import serializers

from src.user.serializers import UserRoleBriefSerializer


class TokenSerializer(serializers.Serializer):
    refresh = serializers.CharField()
    access = serializers.CharField()


class UserProfileResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    uuid = serializers.UUIDField()
    username = serializers.CharField()
    full_name = serializers.CharField()
    first_name = serializers.CharField(allow_blank=True)
    middle_name = serializers.CharField(allow_blank=True)
    last_name = serializers.CharField(allow_blank=True)
    is_superuser = serializers.BooleanField()
    must_change_password = serializers.BooleanField()
    assignment_ai_enabled = serializers.BooleanField(read_only=True)
    phone_no = serializers.CharField(allow_blank=True)
    alternate_phone_no = serializers.CharField(allow_blank=True)
    photo = serializers.URLField(allow_null=True)
    email = serializers.EmailField()
    roles = UserRoleBriefSerializer(many=True, read_only=True)
    permissions = serializers.ListField(child=serializers.CharField())


class UserLoginResponseSerializer(UserProfileResponseSerializer):
    message = serializers.CharField()
    tokens = TokenSerializer()
