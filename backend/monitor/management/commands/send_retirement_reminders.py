from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from monitor.models import DeploymentInventory, NotificationLog, RetirementReminder
from monitor.services import build_project_digest_items, send_email_notification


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

            rep_name = deployment.rep_name or "Model owner"
            version_text = (
                f" version {deployment.model_version}"
                if deployment.model_version
                else ""
            )
            subject = f"Model retirement in {days_remaining} days: {deployment.model_name}"
            _, digest_items = build_project_digest_items(
                deployment.project_name,
                days_window=60,
            )
            digest = "\n".join(f"• {item}" for item in digest_items)
            body = (
                f"Hi {rep_name},\n\n"
                f"This is an automatic reminder that {deployment.model_name}{version_text} "
                f"for project {deployment.project_name} is scheduled to retire on {retirement_date.isoformat()} "
                f"({days_remaining} days remaining).\n"
                f"Successor model: {deployment.successor_model or 'Not specified'}.\n\n"
                "Project lifecycle details:\n"
                f"{digest or '• No other retirement or API parameter changes were found.'}\n\n"
                "Please plan the migration before the retirement date.\n\n"
                "Regards,\nModel Lifecycle Monitor"
            )

            reminder.recipient_email = deployment.rep_email
            reminder.last_attempt_at = timezone.now()
            reminder.last_error = ""
            if not deployment.rep_email:
                reminder.status = RetirementReminder.Status.SKIPPED
                reminder.last_error = "Deployment representative email is missing."
                reminder.save()
                NotificationLog.objects.create(
                    project_name=deployment.project_name,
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
                )
            except Exception as exc:
                reminder.status = RetirementReminder.Status.FAILED
                reminder.last_error = str(exc)
                reminder.save()
                NotificationLog.objects.create(
                    project_name=deployment.project_name,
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
                project_name=deployment.project_name,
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
