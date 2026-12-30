import django_filters

from .models import Event


class EventFilter(django_filters.FilterSet):
    starts_after = django_filters.IsoDateTimeFilter(field_name="starts_at", lookup_expr="gte")
    starts_before = django_filters.IsoDateTimeFilter(field_name="starts_at", lookup_expr="lte")
    city = django_filters.CharFilter(field_name="city", lookup_expr="iexact")
    max_price = django_filters.NumberFilter(field_name="tiers__price", lookup_expr="lte")
    organizer = django_filters.NumberFilter(field_name="organizer_id")

    class Meta:
        model = Event
        fields = ["status", "organizer", "city"]

    @property
    def qs(self):  # type: ignore[no-untyped-def]
        # max_price joins tiers; avoid duplicate events when several tiers match
        return super().qs.distinct()
