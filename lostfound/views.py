from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .models import Item, Claim, Message, Notification, Category, ItemStatusHistory
from .forms import ReportItemForm, ClaimForm, MessageForm, ItemSearchForm
from . import services


def _student_required(view_func):
    """Decorator: requires login AND student role."""

    def wrapped(request, *args, **kwargs):
        if request.user.is_admin_user and not request.user.is_student:
            messages.error(request, 'Admin accounts cannot perform student actions.')
            return redirect('dashboard:admin_dashboard')
        return view_func(request, *args, **kwargs)
    return wrapped


def landing_page(request):
    """Public landing page with statistics."""
    stats = {
        'total_lost': Item.objects.filter(
            report_type=Item.ReportType.LOST, status=Item.Status.ACTIVE
        ).count(),
        'total_found': Item.objects.filter(
            report_type=Item.ReportType.FOUND, status=Item.Status.ACTIVE
        ).count(),
        'total_returned': Item.objects.filter(status=Item.Status.RETURNED).count(),
    }
    recent_items = Item.objects.filter(
        status=Item.Status.ACTIVE
    ).select_related('category', 'user').order_by('-created_at')[:6]

    return render(request, 'landing.html', {'stats': stats, 'recent_items': recent_items})


def _get_item_queryset(report_type, search_form):
    """Build filtered queryset from search form."""
    qs = Item.objects.filter(
        report_type=report_type,
        status=Item.Status.ACTIVE,
    ).select_related('category', 'user')

    search_form.is_valid()
    q = search_form.cleaned_data.get('q')
    category = search_form.cleaned_data.get('category')
    location = search_form.cleaned_data.get('location')
    date_from = search_form.cleaned_data.get('date_from')
    date_to = search_form.cleaned_data.get('date_to')
    sort = search_form.cleaned_data.get('sort') or '-created_at'

    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(description__icontains=q) | Q(location__icontains=q))
    if category:
        qs = qs.filter(category=category)
    if location:
        qs = qs.filter(location__icontains=location)
    if date_from:
        qs = qs.filter(report_date__gte=date_from)
    if date_to:
        qs = qs.filter(report_date__lte=date_to)
    qs = qs.order_by(sort)

    return qs


def lost_items(request):
    form = ItemSearchForm(request.GET)
    qs = _get_item_queryset(Item.ReportType.LOST, form)
    paginator = Paginator(qs, 12)
    page = paginator.get_page(request.GET.get('page'))
    pagination_params = request.GET.copy()
    pagination_params.pop('page', None)
    return render(request, 'student/lost_items.html', {
        'page_obj': page, 'form': form, 'report_type': 'LOST',
        'categories': Category.objects.all(),
        'pagination_query': pagination_params.urlencode(),
    })


def found_items(request):
    form = ItemSearchForm(request.GET)
    qs = _get_item_queryset(Item.ReportType.FOUND, form)
    paginator = Paginator(qs, 12)
    page = paginator.get_page(request.GET.get('page'))
    pagination_params = request.GET.copy()
    pagination_params.pop('page', None)
    return render(request, 'student/found_items.html', {
        'page_obj': page, 'form': form, 'report_type': 'FOUND',
        'categories': Category.objects.all(),
        'pagination_query': pagination_params.urlencode(),
    })


def item_detail(request, pk):
    item = get_object_or_404(
        Item.objects.select_related('category', 'user').prefetch_related('status_history'),
        pk=pk
    )
    active_claim = Claim.objects.filter(
        item=item,
        status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
    ).select_related('claimant').order_by('created_at').first()
    existing_claim = None
    can_claim = False
    if request.user.is_authenticated:
        existing_claim = Claim.objects.filter(
            item=item, claimant=request.user
        ).order_by('-created_at').first()
        can_claim = (
            request.user.is_student
            and item.report_type == Item.ReportType.FOUND
            and item.status == Item.Status.ACTIVE
            and item.user != request.user
            and active_claim is None
        )

    return render(request, 'student/item_detail.html', {
        'item': item,
        'existing_claim': existing_claim,
        'active_claim': active_claim,
        'can_claim': can_claim,
        'can_resolve': (
            item.status == Item.Status.CLAIMED
            and active_claim is not None
            and request.user.is_authenticated
            and request.user in (item.user, active_claim.claimant)
        ),
        'history': item.status_history.select_related('changed_by').all(),
    })


@_student_required
def report_lost(request):
    return _report_item(request, Item.ReportType.LOST)


@_student_required
def report_found(request):
    return _report_item(request, Item.ReportType.FOUND)


def _report_item(request, report_type):
    """Shared logic for reporting lost or found items."""
    if request.method == 'POST':
        form = ReportItemForm(request.POST, request.FILES)
        form.data = form.data.copy()
        form.data['report_type'] = report_type
        if form.is_valid():
            item = form.save(commit=False)
            item.user = request.user
            item.report_type = report_type
            item.verification_status = Item.VerificationStatus.APPROVED
            item.status = Item.Status.ACTIVE
            item.save()
            messages.success(request, f'Your {report_type.lower()} item report is now visible.')
            return redirect('lostfound:item_detail', pk=item.pk)
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = ReportItemForm(initial={'report_type': report_type})

    template = 'student/report_lost.html' if report_type == Item.ReportType.LOST else 'student/report_found.html'
    return render(request, template, {'form': form, 'report_type': report_type})


@login_required
def my_reports(request):
    """Student's own reported items."""
    items = Item.objects.filter(user=request.user).select_related('category').order_by('-created_at')
    return render(request, 'student/my_reports.html', {'items': items})


@login_required
def edit_report(request, pk):
    """Edit an active item report owned by the current student."""
    item = get_object_or_404(Item, pk=pk, user=request.user)
    if item.status != Item.Status.ACTIVE:
        messages.error(request, 'Only active item reports can be edited.')
        return redirect('lostfound:my_reports')

    if request.method == 'POST':
        form_data = request.POST.copy()
        form_data['report_type'] = item.report_type
        form = ReportItemForm(form_data, request.FILES, instance=item)
        if form.is_valid():
            form.save()
            messages.success(request, 'Item report updated successfully.')
            return redirect('lostfound:my_reports')
    else:
        form = ReportItemForm(instance=item)

    return render(request, 'student/edit_report.html', {'form': form, 'item': item})


@login_required
def delete_report(request, pk):
    """Delete an active item report owned by the current student."""
    item = get_object_or_404(Item, pk=pk, user=request.user)
    if item.status != Item.Status.ACTIVE:
        messages.error(request, 'Only active item reports can be deleted.')
        return redirect('lostfound:my_reports')

    if request.method == 'POST':
        item.delete()
        messages.success(request, 'Item report deleted.')
        return redirect('lostfound:my_reports')

    return render(request, 'student/confirm_delete.html', {'item': item})


@_student_required
def submit_claim(request, item_pk):
    """Reserve an available found item for a student."""
    item = get_object_or_404(
        Item,
        pk=item_pk,
        report_type=Item.ReportType.FOUND,
    )
    if request.method == 'POST':
        form = ClaimForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                item = get_object_or_404(
                    Item.objects.select_for_update(),
                    pk=item_pk,
                    report_type=Item.ReportType.FOUND,
                )
                if item.user == request.user:
                    messages.error(request, 'You cannot claim your own reported item.')
                    return redirect('lostfound:item_detail', pk=item_pk)
                if item.status != Item.Status.ACTIVE or Claim.objects.filter(
                    item=item,
                    status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
                ).exists():
                    messages.warning(request, 'This item has already been claimed.')
                    return redirect('lostfound:item_detail', pk=item_pk)

                claim = form.save(commit=False)
                claim.item = item
                claim.claimant = request.user
                claim.status = Claim.Status.PENDING
                claim.save()
                item.status = Item.Status.CLAIMED
                item.save(update_fields=['status', 'updated_at'])
                ItemStatusHistory.objects.create(
                    item=item,
                    changed_by=request.user,
                    old_status=Item.Status.ACTIVE,
                    new_status=Item.Status.CLAIMED,
                    remarks='The item was reserved by a student claim.',
                )

                services.create_notification(
                    user=item.user,
                    message=f'{request.user.full_name or request.user.username} has claimed your found item "{item.name}". You can now coordinate directly.',
                    notification_type=Notification.NotificationType.CLAIM_SUBMITTED,
                    related_item=item,
                    related_claim=claim,
                )

            messages.success(request, 'The item is reserved for you. You can now contact the finder.')
            return redirect('lostfound:my_claims')
        messages.error(request, 'Please correct the errors below.')
    else:
        form = ClaimForm()
        if item.user == request.user:
            messages.error(request, 'You cannot claim your own reported item.')
            return redirect('lostfound:item_detail', pk=item_pk)
        if item.status != Item.Status.ACTIVE or Claim.objects.filter(
            item=item,
            status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
        ).exists():
            messages.warning(request, 'This item has already been claimed.')
            return redirect('lostfound:item_detail', pk=item_pk)

    return render(request, 'student/submit_claim.html', {'form': form, 'item': item})


@_student_required
@require_POST
def withdraw_claim(request, pk):
    """Release a found item by withdrawing the claimant's active claim."""
    with transaction.atomic():
        claim = get_object_or_404(
            Claim.objects.select_for_update().select_related('item', 'item__user'),
            pk=pk,
            claimant=request.user,
            status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
        )
        item = Item.objects.select_for_update().get(pk=claim.item_id)
        if item.status != Item.Status.CLAIMED:
            messages.error(request, 'This claim can no longer be withdrawn.')
            return redirect('lostfound:my_claims')

        claim.status = Claim.Status.REJECTED
        claim.save(update_fields=['status', 'updated_at'])
        other_active_claims = Claim.objects.filter(
            item=item,
            status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
        ).exclude(pk=claim.pk)
        if not other_active_claims.exists():
            item.status = Item.Status.ACTIVE
            item.save(update_fields=['status', 'updated_at'])
            ItemStatusHistory.objects.create(
                item=item,
                changed_by=request.user,
                old_status=Item.Status.CLAIMED,
                new_status=Item.Status.ACTIVE,
                remarks='The claimant withdrew the claim.',
            )
        services.create_notification(
            user=item.user,
            message=f'The claim for "{item.name}" was withdrawn.',
            notification_type=Notification.NotificationType.GENERAL,
            related_item=item,
            related_claim=claim,
        )

    messages.success(request, 'Your claim was withdrawn.')
    return redirect('lostfound:my_claims')


@_student_required
@require_POST
def resolve_item(request, pk):
    """Allow either participant to confirm that the item was handed over."""
    item = get_object_or_404(Item, pk=pk)
    if services.mark_item_returned(item, request.user):
        messages.success(request, 'The item has been marked as returned.')
    else:
        messages.error(request, 'Only the finder or claimant can resolve an active claim.')
    return redirect('lostfound:item_detail', pk=pk)


@login_required
def my_claims(request):
    """List all claims submitted by the current student."""
    claims = Claim.objects.filter(
        claimant=request.user
    ).select_related('item', 'item__category', 'reviewed_by').order_by('-created_at')
    return render(request, 'student/my_claims.html', {'claims': claims})


@login_required
def notifications_view(request):
    """List notifications for the current user."""
    # Handle AJAX unread count polling
    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('format') == 'json':
        unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        return JsonResponse({'unread_count': unread_count})

    notifs = Notification.objects.filter(
        user=request.user
    ).select_related('related_item', 'related_claim').order_by('-created_at')

    paginator = Paginator(notifs, 20)
    page = paginator.get_page(request.GET.get('page'))

    # Mark only notifications displayed on this page as read.
    unread_ids = [
        notification.pk for notification in page.object_list
        if not notification.is_read
    ]
    if unread_ids:
        Notification.objects.filter(
            user=request.user,
            id__in=unread_ids,
            is_read=False,
        ).update(is_read=True)
        for notification in page.object_list:
            notification.is_read = True

    return render(request, 'student/notifications.html', {'page_obj': page})


@login_required
def messages_inbox(request):
    """Show all conversations for the current user."""
    from django.db.models import Max, Subquery, OuterRef

    # Get distinct conversations (item + other_user pairs)
    sent = Message.objects.filter(sender=request.user).values('item', 'receiver').distinct()
    received = Message.objects.filter(receiver=request.user).values('item', 'sender').distinct()

    # Build conversation list
    conversations = []
    seen = set()

    for msg_set, other_field in [(Message.objects.filter(sender=request.user), 'receiver'),
                                   (Message.objects.filter(receiver=request.user), 'sender')]:
        for msg in msg_set.select_related('item', 'sender', 'receiver').order_by('-created_at'):
            other_user = getattr(msg, other_field)
            key = (msg.item_id, min(request.user.id, other_user.id), max(request.user.id, other_user.id))
            if key not in seen:
                seen.add(key)
                conversations.append({
                    'item': msg.item,
                    'other_user': other_user,
                    'last_message': msg,
                    'unread_count': Message.objects.filter(
                        item=msg.item, sender=other_user, receiver=request.user, is_read=False
                    ).count(),
                })

    return render(request, 'student/messages_inbox.html', {'conversations': conversations})


@login_required
def message_conversation(request, item_pk, other_user_pk):
    """View and send messages in a conversation."""
    from accounts.models import User as UserModel
    item = get_object_or_404(Item, pk=item_pk)
    other_user = get_object_or_404(UserModel, pk=other_user_pk)

    # Authorization: only item reporter or approved claimant can message
    active_claim = Claim.objects.filter(
        item=item,
        status__in=(Claim.Status.PENDING, Claim.Status.APPROVED),
    ).order_by('created_at').first()
    authorized_users = [item.user]
    if active_claim:
        authorized_users.append(active_claim.claimant)

    if request.user not in authorized_users or other_user not in authorized_users:
        messages.error(request, 'You are not authorized to view this conversation.')
        return redirect('lostfound:messages_inbox')

    if request.method == 'POST':
        form = MessageForm(request.POST)
        if form.is_valid():
            msg = form.save(commit=False)
            msg.sender = request.user
            msg.receiver = other_user
            msg.item = item
            msg.save()

            # Notify receiver
            services.create_notification(
                user=other_user,
                message=f'New message from {request.user.full_name or request.user.username} about "{item.name}".',
                notification_type=Notification.NotificationType.MESSAGE_RECEIVED,
                related_item=item,
            )

            return redirect('lostfound:message_conversation', item_pk=item_pk, other_user_pk=other_user_pk)
    else:
        form = MessageForm()

    # Mark received messages as read
    Message.objects.filter(item=item, sender=other_user, receiver=request.user, is_read=False).update(is_read=True)

    convo_messages = Message.objects.filter(
        item=item
    ).filter(
        Q(sender=request.user, receiver=other_user) | Q(sender=other_user, receiver=request.user)
    ).select_related('sender', 'receiver').order_by('created_at')

    return render(request, 'student/message_conversation.html', {
        'convo_messages': convo_messages,
        'form': form,
        'item': item,
        'other_user': other_user,
    })
