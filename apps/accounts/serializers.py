from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers

from apps.events.models import Organizer

from .models import User


class RegisterSerializer(serializers.ModelSerializer[User]):
    password = serializers.CharField(write_only=True, validators=[validate_password])
    organizer_name = serializers.CharField(write_only=True, required=False, allow_blank=False)

    class Meta:
        model = User
        fields = ("id", "username", "email", "password", "role", "organizer_name")

    def validate(self, attrs: dict) -> dict:
        if attrs.get("role") == User.Role.ORGANIZER and not attrs.get("organizer_name"):
            raise serializers.ValidationError(
                {"organizer_name": "Required when registering as an organizer."}
            )
        return attrs

    @transaction.atomic
    def create(self, validated_data: dict) -> User:
        organizer_name = validated_data.pop("organizer_name", None)
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        if user.is_organizer:
            Organizer.objects.create(owner=user, name=organizer_name)
        return user
