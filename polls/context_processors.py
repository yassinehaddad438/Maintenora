MEDICAL = "medical_staff"
TECHNICIAN = "technician"


def roles(request):
    user = request.user
    if not user.is_authenticated:
        return {"is_technician": False, "is_medical": False}
    groups = set(user.groups.values_list("name", flat=True))
    return {
        "is_technician": user.is_superuser or TECHNICIAN in groups,
        "is_medical": user.is_superuser or MEDICAL in groups,
    }
