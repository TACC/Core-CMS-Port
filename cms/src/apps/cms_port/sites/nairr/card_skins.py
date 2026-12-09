"""NAIRR-only extensions to Core-CMS ``taccsite_card`` (Card plugin)."""

from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

# Card form **Card style** value (``Style.class_name``); label is **Statistic**.
NAIRR_CARD_SKIN_STATISTIC = 'card--statistic'


def _patch_skin_modifier() -> None:
    import taccsite_card.cms_plugins as card_plugins
    import taccsite_card.utils as card_utils

    if getattr(card_utils, '_nairr_statistic_skin_patched', False):
        return
    original = card_utils.class_name_to_skin_modifier

    def class_name_to_skin_modifier(class_name):
        if class_name == NAIRR_CARD_SKIN_STATISTIC:
            return class_name
        return original(class_name)

    card_utils.class_name_to_skin_modifier = class_name_to_skin_modifier
    card_plugins.class_name_to_skin_modifier = class_name_to_skin_modifier
    card_utils._nairr_statistic_skin_patched = True


def _patch_attributes_str_rendering() -> None:
    """``attributes_str`` is pre-rendered HTML; auto-escape breaks ``style`` on cards."""
    import taccsite_card.cms_plugins as card_plugins
    import taccsite_card.utils as card_utils

    if getattr(card_utils, '_nairr_attributes_str_patched', False):
        return
    original = card_utils.attributes_str_without_class

    def attributes_str_without_class(instance):
        rendered = original(instance)
        return mark_safe(rendered) if rendered else rendered

    card_utils.attributes_str_without_class = attributes_str_without_class
    # ``cms_plugins`` imports the util at module load; keep that binding in sync.
    card_plugins.attributes_str_without_class = attributes_str_without_class
    card_utils._nairr_attributes_str_patched = True


def register_nairr_card_skins() -> None:
    """Register the NAIRR Statistic skin for Card editing and rendering."""
    from djangocms_style.models import Style

    import taccsite_card.constants as card_constants
    import taccsite_card.forms as card_forms

    base_choices = tuple(
        (value, label)
        for value, label in card_constants.CARD_SKIN_CLASS_NAME_CHOICES
        if value != NAIRR_CARD_SKIN_STATISTIC
    )
    statistic_choice = (NAIRR_CARD_SKIN_STATISTIC, _('Statistic'))
    extended = (*base_choices, statistic_choice)
    card_constants.CARD_SKIN_CLASS_NAME_CHOICES = extended
    # ``forms`` imports choices at module load; keep its binding in sync.
    card_forms.CARD_SKIN_CLASS_NAME_CHOICES = extended

    # ModelForm checks the shared Style model's choices after validating the dropdown.
    class_name_field = Style._meta.get_field('class_name')
    if NAIRR_CARD_SKIN_STATISTIC not in dict(class_name_field.choices):
        class_name_field.choices = (*class_name_field.choices, statistic_choice)

    _patch_skin_modifier()
    _patch_attributes_str_rendering()
