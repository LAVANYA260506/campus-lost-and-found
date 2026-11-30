"""
Business logic services for the lostfound app.
All database-critical operations use transaction.atomic() for data integrity.
"""
from django.db import transaction

from .models import Claim, Item, ItemStatusHistory, Notification


def create_notification(user, message, notification_type, related_item=None, related_claim=None):
    """Create a notification for a user."""
    Notification.objects.create(
        user=user,
        message=message,
        notification_type=notification_type,
        related_item=related_item,
        related_claim=related_claim,
    )


@transaction.atomic
def mark_item_returned(item, changed_by):
    """Mark a claimed item returned when either participant confirms handover."""
    item = Item.objects.select_for_update().get(pk=item.pk)
    if item.report_type != Item.ReportType.FOUND or item.status != Item.Status.CLAIMED:
        return False

    active_claim = Claim.objects.select_for_update().filter(
        item=item,
        status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
    ).order_by('created_at').first()
    if not active_claim or changed_by not in (item.user, active_claim.claimant):
        return False

    item.status = Item.Status.RETURNED
    item.save(update_fields=['status', 'updated_at'])
    ItemStatusHistory.objects.create(
        item=item,
        changed_by=changed_by,
        old_status=Item.Status.CLAIMED,
        new_status=Item.Status.RETURNED,
        remarks='Finder or claimant confirmed the handover.',
    )

    create_notification(
        user=item.user,
        message=f'The item "{item.name}" has been marked as returned.',
        notification_type=Notification.NotificationType.ITEM_RETURNED,
        related_item=item,
        related_claim=active_claim,
    )
    if active_claim.claimant_id != item.user_id:
        create_notification(
            user=active_claim.claimant,
            message=f'The item "{item.name}" has been marked as returned.',
            notification_type=Notification.NotificationType.ITEM_RETURNED,
            related_item=item,
            related_claim=active_claim,
        )
    return True
