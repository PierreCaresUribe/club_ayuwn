"""Initial sporting categories, independent of training groups (HU03)."""
from .models import StudentCategory, StudentChange


def category_options():
    return [{"code": code, "name": label} for code, label in StudentCategory.choices]


def category_data(student):
    return {
        "category": student.category,
        "category_name": student.get_category_display() if student.category else None,
    }


def record_initial_category(actor, student, extra_changes=None):
    StudentChange.objects.create(actor=actor, student=student, changes={**(extra_changes or {}),
        "category": {"before": None, "after": {
            "code": student.category, "name": student.get_category_display(),
        }},
    })
