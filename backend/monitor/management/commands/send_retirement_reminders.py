from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from monitor.models import DeploymentInventory, NotificationLog, RetirementReminder
from monitor.services import build_manual_notification_digest, format_project_name, send_email_notification


class Command(BaseCommand):
    help = "Send automatic email reminders exactly 60 days before model retirement."

    def handle(self, *args, **options):
        today = date.today()
        latest_reminder_date = today + timedelta(days=60)
        deployments = {
            deployment.pk: deployment
            for deployment in DeploymentInventory.objects.filter(
                retirement_date__gte=today,
                retirement_date__lte=latest_reminder_date,
            )
        }

        sent_count = 0
        skipped_count = 0
        failed_count = 0

        for deployment in deployments.values():
            retirement_date = deployment.retirement_date
            days_remaining = (retirement_date - today).days
            reminder, _ = RetirementReminder.objects.get_or_create(
                deployment=deployment,
                retirement_date=retirement_date,
                defaults={"recipient_email": deployment.rep_email},
            )
            if reminder.status == RetirementReminder.Status.SENT:
                continue
            if (
                reminder.status == RetirementReminder.Status.SKIPPED
                and not deployment.rep_email
            ):
                skipped_count += 1
                continue

            digest = build_manual_notification_digest(
                deployment.project_name,
                rep_name=deployment.rep_name or None,
                days_window=60,
            )
            rep_name = digest["rep_name"]
            subject = digest["subject"]
            body = digest["body"]
            html_body = digest["html_body"]

            reminder.recipient_email = deployment.rep_email
            reminder.last_attempt_at = timezone.now()
            reminder.last_error = ""
            if not deployment.rep_email:
                reminder.status = RetirementReminder.Status.SKIPPED
                reminder.last_error = "Deployment representative email is missing."
                reminder.save()
                NotificationLog.objects.create(
                    project_name=format_project_name(deployment.project_name),
                    recipient_name=rep_name,
                    recipient_email="",
                    subject=subject,
                    body=body,
                    delivery_mode="Automatic",
                    status="Failed",
                )
                skipped_count += 1
                self.stderr.write(
                    f"Skipped {deployment.deployment_id}: representative email is missing."
                )
                continue

            reminder.status = RetirementReminder.Status.PENDING
            reminder.save()
            try:
                delivery_mode, delivery_status = send_email_notification(
                    deployment.rep_email,
                    subject,
                    body,
                    html_body=html_body,
                )
            except Exception as exc:
                reminder.status = RetirementReminder.Status.FAILED
                reminder.last_error = str(exc)
                reminder.save()
                NotificationLog.objects.create(
                    project_name=format_project_name(deployment.project_name),
                    recipient_name=rep_name,
                    recipient_email=deployment.rep_email,
                    subject=subject,
                    body=body,
                    delivery_mode="Automatic",
                    status="Failed",
                )
                failed_count += 1
                self.stderr.write(
                    f"Failed to notify {deployment.rep_email} for {deployment.deployment_id}: {exc}"
                )
                continue

            reminder.status = RetirementReminder.Status.SENT
            reminder.sent_at = timezone.now()
            reminder.save()
            NotificationLog.objects.create(
                project_name=format_project_name(deployment.project_name),
                recipient_name=rep_name,
                recipient_email=deployment.rep_email,
                subject=subject,
                body=body,
                delivery_mode=delivery_mode,
                status=delivery_status,
            )
            sent_count += 1

        self.stdout.write(
            f"Retirement reminders complete: {sent_count} sent, "
            f"{skipped_count} skipped, {failed_count} failed."
        )
        if failed_count:
            raise CommandError(f"{failed_count} retirement reminder(s) failed; see notification logs.")
