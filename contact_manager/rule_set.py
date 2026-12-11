"""Shared rule registration for CLI and graphical review."""

from . import address_rules, email_rules, name_rules, organization_rules, phone_rules, remaining_rules, repeated_fields


def rules(*, name_order=None, phone_format=phone_rules.Format.INTERNATIONAL, phone_region=None,
          region_style=address_rules.Style.ABBREVIATED, street_style=address_rules.Style.ABBREVIATED, alternate_regions=()):
    return (
        *name_rules.build_rules(name_order),
        *phone_rules.build_rules(phone_format, phone_region, alternate_regions),
        *email_rules.build_rules(),
        *address_rules.build_rules(region_style, street_style),
        *organization_rules.build_rules(),
        *remaining_rules.build_rules(),
        *repeated_fields.build_rules(),
    )
