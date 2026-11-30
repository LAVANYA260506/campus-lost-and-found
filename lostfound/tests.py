from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from accounts.models import User
from lostfound.models import Category, Item, Claim, Message, Notification, ItemStatusHistory
from lostfound.forms import ReportItemForm
from lostfound import services


class LostFoundComprehensiveTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Users
        self.student1 = User.objects.create_user(
            username='student1', password='password123',
            email='student1@college.edu', full_name='Alice Student',
            usn='1RV22CS001', role=User.Role.STUDENT
        )
        self.student2 = User.objects.create_user(
            username='student2', password='password123',
            email='student2@college.edu', full_name='Bob Student',
            usn='1RV22EC002', role=User.Role.STUDENT
        )
        self.student3 = User.objects.create_user(
            username='student3', password='password123',
            email='student3@college.edu', full_name='Charlie Student',
            usn='1RV22ME003', role=User.Role.STUDENT
        )
        self.admin_user = User.objects.create_superuser(
            username='adminuser', password='adminpassword',
            email='admin@college.edu', full_name='Proctor Admin',
            role=User.Role.ADMIN
        )

        # Categories
        self.cat_electronics = Category.objects.create(name='Electronics & Gadgets')
        self.cat_keys = Category.objects.create(name='Keys & Keychains')

        # Existing Approved Found Item reported by student1
        self.found_item = Item.objects.create(
            user=self.student1,
            category=self.cat_electronics,
            name='Sony WH-1000XM4 Headphones',
            description='Black over-ear headphones found in Library reading room.',
            report_type=Item.ReportType.FOUND,
            location='Library 2nd Floor',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.APPROVED,
            status=Item.Status.ACTIVE,
        )

    # ── Item Reporting & Visibility ──────────────────────────────

    def test_report_form_has_default_category_options(self):
        category_choices = list(ReportItemForm().fields['category'].queryset.values_list('name', flat=True))
        self.assertIn('Electronics & Gadgets', category_choices)
        self.assertIn('Other / Miscellaneous', category_choices)

    def test_report_lost_item_is_immediately_visible(self):
        self.client.login(username='student1', password='password123')
        url = reverse('lostfound:report_lost')
        data = {
            'name': 'Titan Blue Dial Watch',
            'category': self.cat_electronics.pk,
            'description': 'Silver strap wrist watch left in computer lab 3.',
            'report_type': 'FOUND',
            'location': 'CS Lab 3',
            'report_date': timezone.now().date().isoformat(),
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        item = Item.objects.get(name='Titan Blue Dial Watch')
        self.assertEqual(item.report_type, Item.ReportType.LOST)
        self.assertEqual(item.verification_status, Item.VerificationStatus.APPROVED)
        self.assertEqual(item.status, Item.Status.ACTIVE)
        self.assertEqual(item.user, self.student1)

        response = self.client.get(reverse('lostfound:lost_items'))
        self.assertContains(response, 'Titan Blue Dial Watch')

    def test_edit_report_preserves_report_type_when_posted_or_tampered(self):
        item = Item.objects.create(
            user=self.student1,
            category=self.cat_electronics,
            name='Pending Lost Item',
            description='Original description',
            report_type=Item.ReportType.LOST,
            location='Old location',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.PENDING,
        )
        self.client.login(username='student1', password='password123')
        url = reverse('lostfound:edit_report', args=[item.pk])
        report_data = {
            'name': 'Updated Lost Item',
            'category': self.cat_electronics.pk,
            'description': 'Updated description',
            'location': 'New location',
            'report_date': timezone.now().date().isoformat(),
        }

        response = self.client.post(url, report_data)
        self.assertRedirects(response, reverse('lostfound:my_reports'))
        item.refresh_from_db()
        self.assertEqual(item.name, 'Updated Lost Item')
        self.assertEqual(item.report_type, Item.ReportType.LOST)

        report_data['name'] = 'Tampered Report Type'
        report_data['report_type'] = Item.ReportType.FOUND
        response = self.client.post(url, report_data)
        self.assertRedirects(response, reverse('lostfound:my_reports'))
        item.refresh_from_db()
        self.assertEqual(item.name, 'Tampered Report Type')
        self.assertEqual(item.report_type, Item.ReportType.LOST)

    def test_active_reports_are_public_without_login_regardless_of_legacy_verification(self):
        pending_item = Item.objects.create(
            user=self.student1,
            category=self.cat_electronics,
            name='Pending Laptop Charger',
            description='Black 65W charger',
            report_type=Item.ReportType.LOST,
            location='Audi 2',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.PENDING,
        )

        response = self.client.get(reverse('lostfound:lost_items'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pending Laptop Charger')
        self.assertIn(pending_item, response.context['page_obj'].object_list)

    def test_active_item_detail_is_public_even_with_legacy_pending_verification(self):
        unapproved = Item.objects.create(
            user=self.student1,
            category=self.cat_keys,
            name='Secret Brass Key',
            description='Dorm room key',
            report_type=Item.ReportType.LOST,
            location='Hostel Block',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.PENDING,
        )
        response = self.client.get(reverse('lostfound:item_detail', args=[unapproved.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Secret Brass Key')

    def test_found_report_is_immediately_visible_in_public_listing(self):
        self.client.login(username='student1', password='password123')
        response = self.client.post(reverse('lostfound:report_found'), {
            'name': 'Instantly Found Calculator',
            'category': self.cat_electronics.pk,
            'description': 'Blue calculator found in lecture hall.',
            'location': 'Lecture Hall 2',
            'report_date': timezone.now().date().isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        self.client.logout()
        response = self.client.get(reverse('lostfound:found_items'))
        self.assertContains(response, 'Instantly Found Calculator')

    # ── Search & Filter ──────────────────────────────────────────

    def test_search_by_keyword_and_category(self):
        self.client.login(username='student2', password='password123')
        url = reverse('lostfound:found_items')
        
        # Search by keyword
        resp_match = self.client.get(url, {'q': 'Headphones'})
        self.assertContains(resp_match, 'Sony WH-1000XM4')

        resp_nomatch = self.client.get(url, {'q': 'Umbrella'})
        self.assertNotContains(resp_nomatch, 'Sony WH-1000XM4')

        # Filter by matching category
        resp_cat = self.client.get(url, {'category': self.cat_electronics.pk})
        self.assertContains(resp_cat, 'Sony WH-1000XM4')

        # Filter by non-matching category
        resp_cat_diff = self.client.get(url, {'category': self.cat_keys.pk})
        self.assertNotContains(resp_cat_diff, 'Sony WH-1000XM4')

    def test_invalid_search_fields_preserve_valid_filters_and_show_errors(self):
        matching_item = Item.objects.create(
            user=self.student1,
            category=self.cat_electronics,
            name='Sony Charger',
            description='Found near the Library',
            report_type=Item.ReportType.FOUND,
            location='Library',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.APPROVED,
        )
        Item.objects.create(
            user=self.student1,
            category=self.cat_electronics,
            name='Sony Gym Bag',
            description='Found near the gym',
            report_type=Item.ReportType.FOUND,
            location='Gym',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.APPROVED,
        )
        Item.objects.create(
            user=self.student1,
            category=self.cat_keys,
            name='Sony Keychain',
            description='Found in the Library',
            report_type=Item.ReportType.FOUND,
            location='Library',
            report_date=timezone.now().date(),
            verification_status=Item.VerificationStatus.APPROVED,
        )
        self.client.login(username='student2', password='password123')

        response = self.client.get(reverse('lostfound:found_items'), {
            'q': 'Sony',
            'category': str(self.cat_electronics.pk),
            'location': 'Library',
            'date_from': 'not-a-date',
        })

        result_ids = {item.pk for item in response.context['page_obj'].object_list}
        self.assertEqual(result_ids, {matching_item.pk})
        self.assertContains(response, 'Enter a valid date')

        response = self.client.get(reverse('lostfound:found_items'), {
            'q': 'Sony',
            'category': 'invalid-category',
            'location': 'Library',
        })
        result_ids = {item.pk for item in response.context['page_obj'].object_list}
        self.assertEqual(result_ids, {matching_item.pk, self.found_item.pk})
        self.assertContains(response, 'Select a valid choice')

    def test_browse_pagination_preserves_filters_without_duplicate_page(self):
        for report_type in (Item.ReportType.LOST, Item.ReportType.FOUND):
            for index in range(13):
                Item.objects.create(
                    user=self.student1,
                    category=self.cat_electronics,
                    name=f'Match Item {report_type} {index}',
                    description='Found near the Library',
                    report_type=report_type,
                    location='Library',
                    report_date=timezone.now().date(),
                    verification_status=Item.VerificationStatus.APPROVED,
                )

        self.client.login(username='student2', password='password123')
        for route_name in ('lostfound:lost_items', 'lostfound:found_items'):
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name), {
                    'page': '2',
                    'q': 'Match',
                    'category': str(self.cat_electronics.pk),
                    'location': 'Library',
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.context['pagination_query'],
                    f'q=Match&category={self.cat_electronics.pk}&location=Library',
                )
                self.assertContains(
                    response,
                    f'?page=1&amp;q=Match&amp;category={self.cat_electronics.pk}&amp;location=Library',
                )

    # ── Claims Workflow & Concurrency ─────────────────────────────

    def test_student_cannot_claim_own_item(self):
        # student1 reported found_item; student1 cannot claim it
        self.client.login(username='student1', password='password123')
        url = reverse('lostfound:submit_claim', args=[self.found_item.pk])
        response = self.client.get(url)
        self.assertRedirects(response, reverse('lostfound:item_detail', args=[self.found_item.pk]))

    def test_student_can_submit_claim_with_proof(self):
        self.client.login(username='student2', password='password123')
        url = reverse('lostfound:submit_claim', args=[self.found_item.pk])
        claim_data = {
            'description': 'I left my Sony headphones on table 4.',
            'identifying_details': 'Serial # SN99281, small scratch on right ear cup, custom decal on case.',
        }
        response = self.client.post(url, claim_data)
        self.assertRedirects(response, reverse('lostfound:my_claims'))
        self.assertTrue(Claim.objects.filter(item=self.found_item, claimant=self.student2).exists())
        claim = Claim.objects.get(item=self.found_item, claimant=self.student2)
        self.assertEqual(claim.status, Claim.Status.PENDING)
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.CLAIMED)

        # Reporter (student1) receives notification
        self.assertTrue(Notification.objects.filter(
            user=self.student1,
            notification_type=Notification.NotificationType.CLAIM_SUBMITTED
        ).exists())

    def test_duplicate_pending_claim_prevented(self):
        self.client.login(username='student2', password='password123')
        Claim.objects.create(
            item=self.found_item,
            claimant=self.student2,
            description='First claim',
            identifying_details='Serial 123',
            status=Claim.Status.PENDING
        )
        url = reverse('lostfound:submit_claim', args=[self.found_item.pk])
        response = self.client.post(url, {
            'description': 'Duplicate claim attempt',
            'identifying_details': 'Serial 123',
        })
        self.assertRedirects(response, reverse('lostfound:item_detail', args=[self.found_item.pk]))
        # Ensure only 1 claim exists
        self.assertEqual(Claim.objects.filter(item=self.found_item, claimant=self.student2).count(), 1)

    def test_rejected_claim_can_be_retried_from_item_detail(self):
        Claim.objects.create(
            item=self.found_item,
            claimant=self.student2,
            description='First attempt',
            identifying_details='Initial proof',
            status=Claim.Status.REJECTED,
            admin_remarks='Please provide additional details.',
        )
        self.client.login(username='student2', password='password123')
        detail_url = reverse('lostfound:item_detail', args=[self.found_item.pk])

        response = self.client.get(detail_url)
        self.assertContains(response, 'Claim no longer active')
        self.assertContains(
            response,
            f'href="{reverse("lostfound:submit_claim", args=[self.found_item.pk])}"',
        )

        response = self.client.post(
            reverse('lostfound:submit_claim', args=[self.found_item.pk]),
            {
                'description': 'Second attempt',
                'identifying_details': 'Additional identifying proof',
            },
        )
        self.assertRedirects(response, reverse('lostfound:my_claims'))
        self.assertEqual(
            Claim.objects.filter(item=self.found_item, claimant=self.student2).count(),
            2,
        )
        self.assertTrue(Claim.objects.filter(
            item=self.found_item,
            claimant=self.student2,
            status=Claim.Status.PENDING,
        ).exists())

    def test_claim_immediately_reserves_item_and_blocks_competing_claims(self):
        self.client.login(username='student2', password='password123')
        claim_url = reverse('lostfound:submit_claim', args=[self.found_item.pk])
        first_response = self.client.post(claim_url, {
            'description': 'My headphones',
            'identifying_details': 'Distinctive serial number',
        })
        self.assertRedirects(first_response, reverse('lostfound:my_claims'))
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.CLAIMED)

        self.client.login(username='student3', password='password123')
        second_response = self.client.post(claim_url, {
            'description': 'I also lost headphones',
            'identifying_details': 'Another serial number',
        })
        self.assertRedirects(second_response, reverse('lostfound:item_detail', args=[self.found_item.pk]))
        self.assertEqual(Claim.objects.filter(item=self.found_item).count(), 1)

    def test_claim_submission_rejects_reserved_and_resolved_items(self):
        for status in (Item.Status.CLAIMED, Item.Status.RETURNED, Item.Status.CLOSED):
            with self.subTest(status=status):
                item = Item.objects.create(
                    user=self.student1,
                    category=self.cat_electronics,
                    name=f'{status} item',
                    description='Unavailable item',
                    report_type=Item.ReportType.FOUND,
                    location='Library',
                    report_date=timezone.now().date(),
                    status=status,
                )
                self.client.login(username='student2', password='password123')
                response = self.client.post(reverse('lostfound:submit_claim', args=[item.pk]), {
                    'description': 'My item',
                    'identifying_details': 'Proof of ownership',
                })
                self.assertRedirects(response, reverse('lostfound:item_detail', args=[item.pk]))
                self.assertFalse(Claim.objects.filter(item=item, claimant=self.student2).exists())

    def test_mark_item_returned(self):
        Claim.objects.create(
            item=self.found_item, claimant=self.student2,
            description='My headphones', identifying_details='S/N 1',
            status=Claim.Status.PENDING,
        )
        self.found_item.status = Item.Status.CLAIMED
        self.found_item.save(update_fields=['status'])

        self.assertTrue(services.mark_item_returned(self.found_item, self.student2))
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.RETURNED)

        # History record created
        self.assertTrue(ItemStatusHistory.objects.filter(
            item=self.found_item, new_status=Item.Status.RETURNED
        ).exists())

    def test_item_cannot_be_returned_without_an_active_claim(self):
        self.assertFalse(services.mark_item_returned(self.found_item, self.student1))
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.ACTIVE)
        self.assertFalse(Notification.objects.filter(
            user=self.student1,
            notification_type=Notification.NotificationType.ITEM_RETURNED,
        ).exists())

        self.found_item.status = Item.Status.CLAIMED
        self.found_item.save(update_fields=['status'])
        self.assertFalse(services.mark_item_returned(self.found_item, self.student1))
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.CLAIMED)

    def test_returned_item_cannot_be_returned_again(self):
        Claim.objects.create(
            item=self.found_item,
            claimant=self.student2,
            description='My headphones',
            identifying_details='S/N 1',
            status=Claim.Status.PENDING,
        )
        self.found_item.status = Item.Status.CLAIMED
        self.found_item.save(update_fields=['status'])
        self.assertTrue(services.mark_item_returned(self.found_item, self.student1))
        self.assertFalse(services.mark_item_returned(self.found_item, self.student1))
        self.assertEqual(
            ItemStatusHistory.objects.filter(item=self.found_item, new_status=Item.Status.RETURNED).count(),
            1,
        )

    def test_withdrawing_claim_reopens_item_for_another_student(self):
        claim = Claim.objects.create(
            item=self.found_item,
            claimant=self.student2,
            description='First attempt',
            identifying_details='Proof',
            status=Claim.Status.PENDING,
        )
        self.found_item.status = Item.Status.CLAIMED
        self.found_item.save(update_fields=['status'])

        self.client.login(username='student2', password='password123')
        response = self.client.post(reverse('lostfound:withdraw_claim', args=[claim.pk]))
        self.assertRedirects(response, reverse('lostfound:my_claims'))
        self.found_item.refresh_from_db()
        claim.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.ACTIVE)
        self.assertEqual(claim.status, Claim.Status.REJECTED)

        self.client.login(username='student3', password='password123')
        response = self.client.post(reverse('lostfound:submit_claim', args=[self.found_item.pk]), {
            'description': 'Second student claim',
            'identifying_details': 'Proof from second student',
        })
        self.assertRedirects(response, reverse('lostfound:my_claims'))
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, Item.Status.CLAIMED)
        self.assertTrue(Claim.objects.filter(
            item=self.found_item, claimant=self.student3, status=Claim.Status.PENDING
        ).exists())

    def test_complete_direct_lost_found_claim_and_return_flow(self):
        self.client.login(username='student1', password='password123')
        report_data = {
            'category': self.cat_electronics.pk,
            'description': 'Reported during end-to-end flow.',
            'location': 'Student Center',
            'report_date': timezone.now().date().isoformat(),
        }
        lost_response = self.client.post(
            reverse('lostfound:report_lost'),
            {**report_data, 'name': 'Lost E2E Phone'},
        )
        found_response = self.client.post(
            reverse('lostfound:report_found'),
            {**report_data, 'name': 'Found E2E Phone'},
        )
        self.assertEqual(lost_response.status_code, 302)
        self.assertEqual(found_response.status_code, 302)
        lost_item = Item.objects.get(name='Lost E2E Phone')
        found_item = Item.objects.get(name='Found E2E Phone')

        self.client.logout()
        self.assertContains(self.client.get(reverse('lostfound:lost_items')), lost_item.name)
        self.assertContains(self.client.get(reverse('lostfound:found_items')), found_item.name)

        self.client.login(username='student2', password='password123')
        claim_response = self.client.post(
            reverse('lostfound:submit_claim', args=[found_item.pk]),
            {'description': 'I lost this phone.', 'identifying_details': 'Blue case.'},
        )
        self.assertRedirects(claim_response, reverse('lostfound:my_claims'))
        found_item.refresh_from_db()
        claim = Claim.objects.get(item=found_item, claimant=self.student2)
        self.assertEqual(found_item.status, Item.Status.CLAIMED)
        self.assertEqual(claim.status, Claim.Status.PENDING)
        self.assertTrue(Notification.objects.filter(
            user=self.student1,
            notification_type=Notification.NotificationType.CLAIM_SUBMITTED,
            related_claim=claim,
        ).exists())

        conversation_url = reverse(
            'lostfound:message_conversation', args=[found_item.pk, self.student1.pk]
        )
        self.assertEqual(self.client.get(conversation_url).status_code, 200)
        self.client.login(username='student1', password='password123')
        self.assertEqual(self.client.get(conversation_url).status_code, 200)
        self.client.post(conversation_url, {'message_text': 'Let us meet at the student center.'})
        self.assertTrue(Message.objects.filter(
            item=found_item, sender=self.student1, receiver=self.student2
        ).exists())

        resolve_response = self.client.post(reverse('lostfound:resolve_item', args=[found_item.pk]))
        self.assertRedirects(resolve_response, reverse('lostfound:item_detail', args=[found_item.pk]))
        found_item.refresh_from_db()
        self.assertEqual(found_item.status, Item.Status.RETURNED)
        self.assertEqual(
            ItemStatusHistory.objects.filter(
                item=found_item, new_status=Item.Status.RETURNED
            ).count(),
            1,
        )

        self.client.login(username='student3', password='password123')
        retry_response = self.client.post(
            reverse('lostfound:submit_claim', args=[found_item.pk]),
            {'description': 'Retry after return', 'identifying_details': 'Proof'},
        )
        self.assertRedirects(retry_response, reverse('lostfound:item_detail', args=[found_item.pk]))
        self.assertEqual(Claim.objects.filter(item=found_item).count(), 1)

    def test_notifications_mark_only_current_page_as_read(self):
        notifications = [
            Notification.objects.create(
                user=self.student1,
                message=f'Notification {index}',
                notification_type=Notification.NotificationType.GENERAL,
            )
            for index in range(21)
        ]
        self.client.login(username='student1', password='password123')
        url = reverse('lostfound:notifications')

        first_page = self.client.get(url)
        first_page_ids = {
            notification.pk for notification in first_page.context['page_obj'].object_list
        }
        self.assertEqual(len(first_page_ids), 20)
        unread_ids = set(Notification.objects.filter(
            user=self.student1,
            is_read=False,
        ).values_list('pk', flat=True))
        self.assertEqual(len(unread_ids), 1)
        self.assertNotIn(unread_ids.pop(), first_page_ids)

        unread_count = self.client.get(url, {'format': 'json'})
        self.assertEqual(unread_count.json()['unread_count'], 1)

        second_page = self.client.get(url, {'page': 2})
        second_page_ids = {
            notification.pk for notification in second_page.context['page_obj'].object_list
        }
        self.assertEqual(len(second_page_ids), 1)
        self.assertTrue(second_page_ids.issubset({notification.pk for notification in notifications}))
        self.assertFalse(Notification.objects.filter(user=self.student1, is_read=False).exists())
        unread_count = self.client.get(url, {'format': 'json'})
        self.assertEqual(unread_count.json()['unread_count'], 0)

    # ── Authorization & Access Control ────────────────────────────

    def test_student_cannot_access_admin_dashboard(self):
        self.client.login(username='student1', password='password123')
        response = self.client.get(reverse('dashboard:admin_dashboard'))
        self.assertRedirects(response, reverse('dashboard:student_dashboard'))

    def test_student_cannot_access_admin_student_management(self):
        self.client.login(username='student1', password='password123')
        response = self.client.get(reverse('dashboard:admin_students'))
        self.assertRedirects(response, reverse('dashboard:student_dashboard'))

    def test_unauthenticated_redirected_to_login(self):
        response = self.client.get(reverse('dashboard:student_dashboard'))
        self.assertRedirects(response, f"/accounts/login/?next={reverse('dashboard:student_dashboard')}")

    # ── Private Handover Messaging ────────────────────────────────

    def test_messaging_between_finder_and_claimant_without_approval(self):
        Claim.objects.create(
            item=self.found_item, claimant=self.student2,
            description='My headphones', identifying_details='Proof',
            status=Claim.Status.PENDING
        )
        self.found_item.status = Item.Status.CLAIMED
        self.found_item.save(update_fields=['status'])

        # Claimant sends message to finder (student1)
        self.client.login(username='student2', password='password123')
        url = reverse('lostfound:message_conversation', args=[self.found_item.pk, self.student1.pk])
        post_resp = self.client.post(url, {'message_text': 'Hi, can we meet at the library tomorrow at 3 PM?'})
        self.assertRedirects(post_resp, url)

        msg = Message.objects.filter(item=self.found_item, sender=self.student2, receiver=self.student1).first()
        self.assertIsNotNone(msg)
        self.assertEqual(msg.message_text, 'Hi, can we meet at the library tomorrow at 3 PM?')

        # Third party student cannot access the conversation
        self.client.login(username='student3', password='password123')
        forbidden_resp = self.client.get(url)
        self.assertRedirects(forbidden_resp, reverse('lostfound:messages_inbox'))
