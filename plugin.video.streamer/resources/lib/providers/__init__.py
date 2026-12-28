# -*- coding: utf-8 -*-
from .archive_org import ArchiveOrg
from .chitanka import Chitanka
from .eztv import Eztv
from .maimuna import Maimuna
from .rulit import Rulit
from .rutor import Rutor
from .tpb import Tpb
from .yts import Yts

# Order of the providers on the start screen.
PROVIDERS = [Tpb, Rutor, Maimuna, Yts, Eztv, ArchiveOrg, Chitanka, Rulit]
BY_ID = {p.id: p for p in PROVIDERS}


def get_provider(provider_id, **options):
    """options are passed to the provider constructor (e.g. base_url); unknown ones are ignored."""
    return BY_ID.get(provider_id, PROVIDERS[0])(**options)
