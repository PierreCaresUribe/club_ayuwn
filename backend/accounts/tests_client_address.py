from axes.models import AccessAttempt
from django.test import RequestFactory, SimpleTestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from .client_address import get_client_address
from .models import ActivationRequestLimit, User, UserRole
from .tests_activation_service import PASSWORD_A


class ClientAddressTests(SimpleTestCase):
    def resolve(self, peer="10.20.30.40", edge="8.8.8.8", **headers):
        request = RequestFactory().get(
            "/healthz/", REMOTE_ADDR=peer, HTTP_CF_CONNECTING_IP=edge, **headers,
        )
        before = request.META.copy()
        resolved = get_client_address(request)
        self.assertEqual(request.META, before)
        return resolved

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=False)
    def test_local_profile_ignores_every_forwarded_identity(self):
        self.assertEqual(self.resolve(
            HTTP_X_FORWARDED_FOR="9.9.9.9, 1.1.1.1", HTTP_X_REAL_IP="9.9.9.9",
            HTTP_TRUE_CLIENT_IP="9.9.9.9",
        ), "10.20.30.40")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_render_private_peer_uses_single_edge_address_not_xff(self):
        for peer in ("10.1.2.3", "172.18.2.3", "192.168.1.2", "fd00::10"):
            with self.subTest(peer=peer):
                self.assertEqual(self.resolve(peer=peer, HTTP_X_FORWARDED_FOR="9.9.9.9"), "8.8.8.8")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_public_and_unknown_peers_cannot_assert_an_edge_address(self):
        for peer in ("1.1.1.1", "169.254.1.2", "100.64.0.1", "127.0.0.2"):
            with self.subTest(peer=peer):
                self.assertEqual(self.resolve(peer=peer), peer)
        for peer in (None, "", "invalid", "10.1.2.3:80", "fe80::1%eth0"):
            with self.subTest(peer=peer):
                self.assertIsNone(self.resolve(peer=peer))

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_render_loopback_ingress_accepts_valid_edge_metadata(self):
        for peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            with self.subTest(peer=peer):
                self.assertEqual(self.resolve(peer=peer), "8.8.8.8")
                self.assertEqual(self.resolve(peer=peer, edge=None), "127.0.0.1" if "127." in peer else "::1")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=False)
    def test_local_loopback_does_not_trust_edge_or_forwarded_headers(self):
        for peer in ("127.0.0.1", "::1"):
            with self.subTest(peer=peer):
                self.assertEqual(self.resolve(peer=peer, HTTP_X_FORWARDED_FOR="9.9.9.9"), peer)

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_rejects_malformed_multiple_scoped_or_oversized_edge_values(self):
        for value in (None, "", "invalid", "8.8.8.8,9.9.9.9", "8.8.8.8:443", "fe80::1%eth0", "a" * 1000):
            with self.subTest(edge=value):
                self.assertEqual(self.resolve(edge=value), "10.20.30.40")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_rejects_nonpublic_edge_addresses(self):
        for value in ("127.0.0.1", "10.1.2.3", "172.18.2.3", "192.168.1.2", "169.254.1.2", "100.64.0.1", "::1", "fd00::1", "192.0.2.1", "224.0.0.1", "ff02::1", "255.255.255.255"):
            with self.subTest(edge=value):
                self.assertEqual(self.resolve(edge=value), "10.20.30.40")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_canonicalizes_ipv6_and_ipv4_mapped_addresses(self):
        self.assertEqual(self.resolve(edge=" 2606:4700:4700:0:0:0:0:1111 "), "2606:4700:4700::1111")
        self.assertEqual(self.resolve(peer="::ffff:10.1.2.3", edge="::ffff:8.8.8.8"), "8.8.8.8")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_missing_edge_metadata_never_falls_back_to_forwarded_headers(self):
        self.assertEqual(self.resolve(
            edge=None, HTTP_X_FORWARDED_FOR="9.9.9.9", HTTP_X_REAL_IP="1.1.1.1",
            HTTP_TRUE_CLIENT_IP="1.0.0.1",
        ), "10.20.30.40")

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True)
    def test_resolution_does_not_carry_an_address_between_requests(self):
        self.assertEqual(self.resolve(edge="8.8.8.8"), "8.8.8.8")
        self.assertEqual(self.resolve(edge="9.9.9.9"), "9.9.9.9")
        self.assertEqual(self.resolve(edge=None), "10.20.30.40")


@override_settings(TRUST_RENDER_EDGE_CLIENT_IP=True, AXES_FAILURE_LIMIT=2)
class ClientAddressIntegrationTests(TransactionTestCase):
    def setUp(self):
        self.client = APIClient()
        self.person = User.objects.create_user(
            username="persona.proxy", password=PASSWORD_A, role=UserRole.GUARDIAN,
        )

    def login(self, *, edge="8.8.8.8", password="wrong-test-password", xff="1.1.1.1"):
        return self.client.post(
            "/api/auth/login/", {"username": self.person.username, "password": password},
            format="json", REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP=edge,
            HTTP_X_FORWARDED_FOR=xff,
        )

    def test_axes_block_is_per_client_instead_of_shared_private_proxy(self):
        for _ in range(3):
            blocked = self.login()
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(self.login(edge="9.9.9.9", password=PASSWORD_A).status_code, 200)
        self.assertEqual(set(AccessAttempt.objects.values_list("ip_address", flat=True)), {"8.8.8.8"})

    def test_changing_untrusted_xff_does_not_bypass_axes_block(self):
        for _ in range(3):
            self.login()
        self.assertEqual(self.login(xff="9.9.9.9", password=PASSWORD_A).status_code, 429)

    @override_settings(TRUST_RENDER_EDGE_CLIENT_IP=False)
    def test_direct_profile_does_not_let_headers_bypass_the_block(self):
        for _ in range(3):
            self.login()
        self.assertEqual(self.login(edge="9.9.9.9", password=PASSWORD_A).status_code, 429)
        self.assertEqual(set(AccessAttempt.objects.values_list("ip_address", flat=True)), {"127.0.0.1"})

    @override_settings(ACCOUNT_ACTIVATION_REQUEST_LIMIT=1)
    def test_activation_uses_the_same_client_identity_and_ignores_xff(self):
        def activate(edge, xff="1.1.1.1"):
            return self.client.post(
                "/api/auth/activate/", {"username": "unknown.person", "code": "invalid", "new_password": PASSWORD_A},
                format="json", REMOTE_ADDR="127.0.0.1",
                HTTP_CF_CONNECTING_IP=edge, HTTP_X_FORWARDED_FOR=xff,
            )
        self.assertEqual(activate("8.8.8.8").status_code, 400)
        self.assertEqual(activate("9.9.9.9").status_code, 400)
        self.assertEqual(activate("8.8.8.8", "1.0.0.1").status_code, 429)
        self.assertEqual(ActivationRequestLimit.objects.count(), 2)
