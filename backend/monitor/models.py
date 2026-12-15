from django.db import models


class DeploymentInventory(models.Model):
    project_name = models.CharField(max_length=150)
    deployment_id = models.CharField(max_length=150, unique=True)
    model_name = models.CharField(max_length=150)
    model_version = models.CharField(max_length=100, blank=True, default="")
    azure_service = models.CharField(max_length=120, default="Azure OpenAI")
    region = models.CharField(max_length=100, blank=True, default="")
    api_version = models.CharField(max_length=60, blank=True, default="")
    rep_name = models.CharField(max_length=150, blank=True, default="")
    rep_email = models.EmailField(blank=True, default="")

    # Enriched lifecycle fields (matched against deprecations.info)
    lifecycle_status = models.CharField(max_length=40, default="Active")  # Active | Retiring | Deprecated | Unsupported
    deprecated_date = models.DateField(null=True, blank=True)
    retirement_date = models.DateField(null=True, blank=True)
    successor_model = models.CharField(max_length=150, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.project_name} / {self.deployment_id} ({self.model_name})"


class ApiParameterChange(models.Model):
    SEVERITY_CHOICES = [
        ("Breaking", "Breaking"),
        ("Warning", "Warning"),
        ("Info", "Info"),
    ]

    parameter_name = models.CharField(max_length=120)
    change_type = models.CharField(max_length=60)  # removed | added | deprecated | type_changed | required_changed | default_changed
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES)
    summary = models.CharField(max_length=300)
    previous_version = models.CharField(max_length=60)
    latest_version = models.CharField(max_length=60)
    previous_snippet = models.JSONField(default=dict)
    latest_snippet = models.JSONField(default=dict)
    affected_models = models.JSONField(default=list)  # e.g. ["gpt-4o"]
    spec_source = models.URLField(blank=True, default="")
    detected_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-detected_at", "severity"]



class NotificationLog(models.Model):
    STATUS_CHOICES = [
        ("Sent", "Sent"),
        ("Simulated", "Simulated"),
        ("Failed", "Failed"),
    ]

    project_name = models.CharField(max_length=150)
    recipient_name = models.CharField(max_length=150, blank=True, default="")
    recipient_email = models.EmailField(blank=True, default="")
    subject = models.CharField(max_length=300)
    body = models.TextField()
    delivery_mode = models.CharField(max_length=40, default="Simulated")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="Simulated")
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sent_at"]

    def __str__(self):
        return f"{self.project_name} -> {self.recipient_email} ({self.status})"


class RetirementReminder(models.Model):
    class Status(models.TextChoices):
        PENDING = "Pending", "Pending"
        SENT = "Sent", "Sent"
        FAILED = "Failed", "Failed"
        SKIPPED = "Skipped", "Skipped"

    deployment = models.ForeignKey(
        DeploymentInventory,
        on_delete=models.CASCADE,
        related_name="retirement_reminders",
    )
    retirement_date = models.DateField()
    recipient_email = models.EmailField(blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    last_error = models.TextField(blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["deployment", "retirement_date"],
                name="unique_retirement_reminder_per_date",
            ),
        ]

    def __str__(self):
        return f"{self.deployment} retirement reminder ({self.retirement_date}): {self.status}"
