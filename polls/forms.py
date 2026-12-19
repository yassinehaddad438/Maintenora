from django import forms

from .models import Equipment, Maintenance, Ticket


class EquipmentForm(forms.ModelForm):
    class Meta:
        model = Equipment
        fields = ["name", "category", "serial_number", "location", "purchase_date", "status"]
        widgets = {"purchase_date": forms.DateInput(attrs={"type": "date"})}


class TicketForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ["equipment", "title", "description", "priority", "status"]


class MaintenanceForm(forms.ModelForm):
    class Meta:
        model = Maintenance
        fields = ["equipment", "title", "due_date", "interval_days", "status", "notes"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"})}


class ReportPanneForm(forms.ModelForm):
    """Short form for doctors and nurses: equipment, priority, what is wrong."""

    class Meta:
        model = Ticket
        fields = ["equipment", "priority", "description"]
        widgets = {
            "priority": forms.RadioSelect,
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "Que se passe-t-il ?"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["description"].required = True
        equipment = self.fields["equipment"]
        equipment.queryset = Equipment.objects.exclude(status=Equipment.Status.RETIRED)
        equipment.label_from_instance = lambda e: f"{e.name} — {e.location}"
        equipment.empty_label = "Choisir l'équipement"
