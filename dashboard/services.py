"""
Dashboard services — ORM aggregate queries for dashboards.
Demonstrates: COUNT, GROUP BY, annotate, select_related, prefetch_related,
aggregate functions, ordering, filtering.
"""
from django.db.models import Count
from django.db.models.functions import TruncMonth
from django.utils import timezone
import datetime

from lostfound.models import Item, Claim, Notification
from accounts.models import User


def get_student_dashboard_stats(user):
    """Aggregate stats for the student dashboard."""
    items = Item.objects.filter(user=user)
    claims = Claim.objects.filter(claimant=user)

    return {
        'total_items': items.count(),
        'lost_items': items.filter(report_type=Item.ReportType.LOST).count(),
        'found_items': items.filter(report_type=Item.ReportType.FOUND).count(),
        'active_claims': claims.filter(
            status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
            item__status=Item.Status.CLAIMED,
        ).count(),
        'unread_notifications': Notification.objects.filter(user=user, is_read=False).count(),
    }


def get_admin_dashboard_stats():
    """
    Aggregate statistics for admin dashboard.
    Uses ORM COUNT, GROUP BY (via annotate), aggregate functions.
    """
    items = Item.objects.all()
    claims = Claim.objects.all()
    users = User.objects.filter(role=User.Role.STUDENT)

    # Category breakdown — GROUP BY category
    category_stats = (
        Item.objects
        .values('category__name')
        .annotate(count=Count('id'))
        .order_by('-count')[:5]
    )

    # Monthly item reports (last 6 months) - portable across MySQL and SQLite
    six_months_ago = timezone.now().date() - datetime.timedelta(days=180)
    monthly_stats = (
        Item.objects
        .filter(created_at__date__gte=six_months_ago)
        .annotate(month=TruncMonth('created_at'))
        .values('month')
        .annotate(count=Count('id'))
        .order_by('month')
    )

    # Students with most reports
    top_reporters = (
        User.objects
        .filter(role=User.Role.STUDENT)
        .annotate(item_count=Count('items'))
        .order_by('-item_count')[:5]
    )

    return {
        'total_students': users.count(),
        'total_items': items.count(),
        'lost_items': items.filter(report_type=Item.ReportType.LOST).count(),
        'found_items': items.filter(report_type=Item.ReportType.FOUND).count(),
        'active_claims': claims.filter(
            status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
            item__status=Item.Status.CLAIMED,
        ).count(),
        'returned_items': items.filter(status=Item.Status.RETURNED).count(),
        'available_found': items.filter(
            report_type=Item.ReportType.FOUND, status=Item.Status.ACTIVE
        ).count(),
        'category_stats': list(category_stats),
        'monthly_stats': list(monthly_stats),
        'top_reporters': top_reporters,
    }
