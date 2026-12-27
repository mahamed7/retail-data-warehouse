from django import template

from core.importer_text import localise

register = template.Library()
register.filter("importer_text", localise)
