"""Explicitly reviewed creation properties must be verified before provenance."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from mutaui.adapters.mutagen_client import MutagenClient, MutagenError
from mutaui.services.action_planner import ActionPlanner


class _NativeReceiptClient(MutagenClient):
    """Actual planner/client logic, bounded synthetic command output only."""

    def __init__(self, before, after, *, output="Created session new-exact"):
        self.binary = "synthetic"
        self.action_planner = ActionPlanner(now=lambda: 1.0)
        self.last_created_session = ("sync", "previous", ("sync", "create", "/old-a", "/old-b"))
        self.batches = iter((before, after))
        self.output = output
        self.commands = []

    def command(self, arguments, *, timeout=35, readonly=False):
        self.commands.append((tuple(arguments), timeout, readonly))
        if list(arguments[1:]) == ["list", "--template", "{{ json . }}"]:
            assert readonly and timeout == 12
            return json.dumps(next(self.batches))
        if arguments[1] == "create":
            assert not readonly and timeout == 120
            return self.output
        raise AssertionError(f"Unexpected native command: {arguments}")


def _endpoints(kind):
    if kind == "sync":
        return "/synthetic/alpha", "/synthetic/beta"
    return "tcp:127.0.0.1:19001", "tcp:127.0.0.1:19002"


def _row(kind, identifier="new-exact", **fields):
    first, second = _endpoints(kind)
    if kind == "sync":
        row = {
            "identifier": identifier,
            "alpha": {"protocol": 0, "path": first},
            "beta": {"protocol": 0, "path": second},
        }
    else:
        row = {
            "identifier": identifier,
            "source": {"protocol": 0, "endpoint": first},
            "destination": {"protocol": 0, "endpoint": second},
        }
    return {**row, **fields}


class ExplicitCreateReceiptTests(unittest.TestCase):
    def _invoke(self, kind, flags, rows, *, before=(), output="Created session new-exact",
                expected_error=None):
        opts = [*flags, *_endpoints(kind)]
        client = _NativeReceiptClient(list(before), list(rows), output=output)
        with patch("mutaui.services.sync_configuration.compute_global_config_fingerprint",
                   return_value=("synthetic-config", True)):
            plan = client.prepare_create_plan(kind, opts)
            plan = client.consent_action_plan(plan, consent=True)
            if expected_error is None:
                self.assertEqual(
                    client.execute(kind, "create", options=opts, operator_consent=True,
                                   action_plan=plan), output)
                self.assertEqual(client.action_planner.audit[-1].decision, "finished")
                self.assertEqual(client.last_created_session, (kind, "new-exact", (kind,"create",*opts)))
            else:
                with self.assertRaisesRegex(MutagenError, expected_error):
                    client.execute(kind, "create", options=opts, operator_consent=True,
                                   action_plan=plan)
                self.assertEqual(client.action_planner.audit[-1].decision, "stale")
                self.assertIsNone(client.last_created_session)
        listing=(kind,"list","--template","{{ json . }}")
        self.assertEqual(client.commands, [(listing,12,True),
                         ((kind,"create",*opts),120,False),(listing,12,True)])
        return client

    def test_returned_sync_id_with_wrong_explicit_name_is_uncertain(self):
        self._invoke("sync", ["--name=Reviewed"], [_row("sync", name="Different")],
                     expected_error="requested name could not be verified")

    def test_returned_forward_id_with_wrong_explicit_name_is_uncertain(self):
        self._invoke("forward", ["--name=Reviewed"], [_row("forward", name="Different")],
                     expected_error="requested name could not be verified")

    def test_returned_id_with_missing_explicit_name_is_uncertain(self):
        self._invoke("sync", ["--name=Reviewed"], [_row("sync")],
                     expected_error="requested name could not be verified")

    def test_returned_id_with_null_explicit_name_is_uncertain(self):
        self._invoke("sync", ["--name=Reviewed"], [_row("sync", name=None)],
                     expected_error="requested name could not be verified")

    def test_another_new_row_matching_name_cannot_override_returned_id(self):
        self._invoke("sync", ["--name=Reviewed"],
                     [_row("sync", name="Different"), _row("sync", "other-exact", name="Reviewed")],
                     expected_error="does not match observed session|requested name could not be verified")

    def test_matching_name_and_id_allow_other_new_row(self):
        self._invoke("sync", ["--name=Reviewed"],
                     [_row("sync", name="Reviewed"), _row("sync", "other-exact", name="Reviewed")])

    def test_named_receipt_without_cli_id_still_matches(self):
        self._invoke("forward", ["--name=Reviewed"], [_row("forward", name="Reviewed")],
                     output="created")

    def test_named_receipt_without_cli_id_still_rejects_mismatch(self):
        self._invoke("sync", ["--name=Reviewed"], [_row("sync", name="Different")],
                     output="created", expected_error="new exact session ID could not be verified")

    def test_explicit_sync_pause_is_verified(self):
        self._invoke("sync", ["--name=Reviewed", "--paused"],
                     [_row("sync", name="Reviewed", paused=True)])

    def test_explicit_forward_pause_is_verified(self):
        self._invoke("forward", ["--paused"], [_row("forward", paused=True)])

    def test_explicit_sync_pause_false_is_uncertain(self):
        self._invoke("sync", ["--paused"], [_row("sync", paused=False)],
                     expected_error="not confirmed paused")

    def test_explicit_forward_pause_missing_is_uncertain(self):
        self._invoke("forward", ["--paused"], [_row("forward")],
                     expected_error="not confirmed paused")

    def test_explicit_pause_false_without_cli_id_is_uncertain(self):
        self._invoke("sync", ["--paused"], [_row("sync", paused=False)],
                     output="created", expected_error="not confirmed paused")

    def test_explicit_pause_missing_without_cli_id_is_uncertain(self):
        self._invoke("forward", ["--paused"], [_row("forward")],
                     output="created", expected_error="not confirmed paused")

    def test_no_explicit_pause_keeps_legacy_missing_property(self):
        self._invoke("sync", [], [_row("sync")])

    def test_no_explicit_pause_keeps_observed_paused_default(self):
        self._invoke("forward", [], [_row("forward", name="native default", paused=True)])

    def test_existing_returned_id_stays_unverified(self):
        row = _row("sync", name="Reviewed", paused=True)
        self._invoke("sync", ["--name=Reviewed", "--paused"], [row], before=[row],
                     expected_error="identifier returned by CLI could not be verified")

    def test_wrong_endpoint_stays_unverified(self):
        row = _row("sync", name="Reviewed", paused=True, beta={"protocol":0,"path":"/wrong"})
        self._invoke("sync", ["--name=Reviewed", "--paused"], [row],
                     expected_error="endpoints do not match")

    def test_ambiguous_identifier_stays_unverified(self):
        self._invoke("sync", ["--paused"], [_row("sync", paused=True),_row("sync", paused=False)],
                     expected_error="malformed session entries|session list is incomplete")

    def test_receipt_uncertainty_name_is_localized(self):
        from mutaui.ui.preferences import translate_text

        message = ("The create command may have created a session, but the requested name "
                   "could not be verified. Refresh native sessions before retrying.")
        self.assertEqual(translate_text(message, "en"), message)
        self.assertEqual(
            translate_text(message, "cs"),
            "Příkaz mohl relaci vytvořit, ale požadovaný název se nepodařilo ověřit. "
            "Před opakováním obnovte seznam nativních relací.",
        )

    def test_receipt_uncertainty_pause_is_localized(self):
        from mutaui.ui.preferences import translate_text

        message = ("The create command may have created a session that is not confirmed paused. "
                   "Refresh native sessions before retrying.")
        self.assertEqual(translate_text(message, "en"), message)
        self.assertEqual(
            translate_text(message, "cs"),
            "Příkaz mohl vytvořit relaci, u níž není potvrzeno pozastavení. "
            "Před opakováním obnovte seznam nativních relací.",
        )
