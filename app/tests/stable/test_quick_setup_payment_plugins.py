"""Tests for the Stripe and PayPal payment tiles in the ticketing quick setup."""

from types import SimpleNamespace

import pytest
from django.apps import apps

from eventyay.base import plugins as base_plugins
from eventyay.base.models import LogEntry, Team


pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('allow_all_entitlements')]

PAYMENT_PLUGINS = [
    ('payment_stripe__enabled', 'eventyay_stripe'),
    ('payment_paypal__enabled', 'eventyay_paypal'),
]


@pytest.fixture(autouse=True)
def use_testserver_site_url(settings):
    settings.SITE_URL = 'https://testserver'


@pytest.fixture
def quick_setup_url(client, organizer, event, user):
    team = Team.objects.create(organizer=organizer, name='Quick Setup Team', can_change_event_settings=True)
    team.limit_events.add(event)
    team.members.add(user)
    client.force_login(user)
    return f'/control/event/{organizer.slug}/{event.slug}/quickstart/'


@pytest.fixture
def set_available_plugins(monkeypatch):
    """Limit the available plugins to the given modules, whether or not the packages are installed."""

    def set_modules(*modules: str) -> None:
        plugins = [SimpleNamespace(module=module, name=module, visible=True) for module in modules]
        monkeypatch.setattr(base_plugins, 'get_all_plugins', lambda *args, **kwargs: plugins)

    return set_modules


def quick_setup_data(**overrides: str) -> dict[str, str]:
    return {
        'currency': 'USD',
        'form-TOTAL_FORMS': '1',
        'form-INITIAL_FORMS': '0',
        'form-MIN_NUM_FORMS': '0',
        'form-MAX_NUM_FORMS': '1000',
        'form-0-name_0': 'Standard Ticket',
        'form-0-default_price': '10.00',
        'form-0-quota': '100',
        **overrides,
    }


@pytest.mark.skipif(not apps.is_installed('eventyay_stripe'), reason='eventyay_stripe is not installed')
def test_tile_is_shown_for_installed_stripe_plugin(client, quick_setup_url):
    response = client.get(quick_setup_url)

    assert response.status_code == 200
    assert 'id="id_payment_stripe__enabled"' in response.content.decode()


@pytest.mark.parametrize(('field', 'module'), PAYMENT_PLUGINS)
def test_tile_is_shown_only_when_plugin_is_available(client, quick_setup_url, set_available_plugins, field, module):
    set_available_plugins(module)
    assert f'id="id_{field}"' in client.get(quick_setup_url).content.decode()

    set_available_plugins()
    assert f'id="id_{field}"' not in client.get(quick_setup_url).content.decode()


@pytest.mark.parametrize('already_active', [False, True])
@pytest.mark.parametrize(('field', 'module'), PAYMENT_PLUGINS)
def test_selecting_tile_activates_plugin_once(
    client, event, quick_setup_url, set_available_plugins, field, module, already_active
):
    event.plugins = module if already_active else 'eventyay.plugins.manualpayment'
    event.save()
    set_available_plugins(module)

    response = client.post(quick_setup_url, quick_setup_data(**{field: 'on'}))

    assert response.status_code == 302
    event.refresh_from_db()
    assert event.get_plugins().count(module) == 1
    enabled = [
        entry.parsed_data['plugin']
        for entry in LogEntry.objects.filter(event=event, action_type='eventyay.event.plugins.enabled')
    ]
    assert enabled == ([] if already_active else [module])


@pytest.mark.parametrize('module', [module for _, module in PAYMENT_PLUGINS])
def test_error_does_not_ask_for_payment_plugin_when_one_is_active(
    client, event, quick_setup_url, set_available_plugins, module
):
    set_available_plugins(module)
    hint = 'please activate a payment option'

    event.plugins = ''
    event.save()
    assert hint in client.post(quick_setup_url, quick_setup_data()).content.decode()

    event.plugins = module
    event.save()
    assert hint not in client.post(quick_setup_url, quick_setup_data()).content.decode()
