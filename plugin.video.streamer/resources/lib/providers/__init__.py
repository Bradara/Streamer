# -*- coding: utf-8 -*-
from .archive_org import ArchiveOrg
from .rutor import Rutor

# Order must match the "provider" enum in resources/settings.xml.
PROVIDERS = [ArchiveOrg, Rutor]


def get_provider(index=0, **options):
    """options are passed to the provider constructor (e.g. base_url); unknown ones are ignored."""
    try:
        cls = PROVIDERS[index]
    except IndexError:
        cls = PROVIDERS[0]
    return cls(**options)
