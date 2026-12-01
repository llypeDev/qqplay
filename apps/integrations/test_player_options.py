"""What the school's player offers (contract, section 6): the speed menu, the stats
for nerds, the captions, the quality menu, picture-in-picture and full screen are
the school's to decide. The claim ``player`` of a person's token says it; the
session keeps it, and the frame gets it from the server, never from the address
of the page. A key left out keeps the option (everything, as before the claim)."""
from django.urls import reverse

from . import sessions, tokens
from .test_progress import ProgressTestCase
from .tests import IntegrationTestCase

KEYS = ("speed", "stats", "captions", "quality", "pip", "fullscreen", "seek")


def offer(**off):
    """Everything offered, but the options named False here."""
    return {key: off.get(key, True) for key in KEYS}


FULL = offer()


class ClaimTests(IntegrationTestCase):
    def test_the_claim_is_read_and_an_absent_one_means_everything(self):
        self.assertEqual(tokens.verify(self.token()).player, FULL)
        self.assertEqual(tokens.verify(self.token(player=None)).player, FULL)
        self.assertEqual(tokens.verify(self.token(player={"speed": False})).player, offer(speed=False))
        self.assertEqual(tokens.verify(self.token(player={"speed": False, "stats": False})).player,
                         offer(speed=False, stats=False))

    def test_the_four_new_options_are_read_the_same_way(self):
        claim = {"captions": False, "quality": False, "pip": False, "fullscreen": False}
        self.assertEqual(tokens.verify(self.token(player=claim)).player,
                         offer(captions=False, quality=False, pip=False, fullscreen=False))
        self.assertEqual(tokens.verify(self.token(player={"pip": True})).player, FULL)

    def test_a_claim_that_is_not_what_the_contract_says_is_refused(self):
        # An unknown key is refused too: "speeds" must not quietly leave the speed menu on,
        # and "caption" (no s) must not leave the captions on.
        for claim in ({"speed": "no"}, {"speed": 0}, {"speed": None}, {"stats": 1}, {"speeds": False},
                      {"caption": False}, {"fullscreen": "off"}, {"pip": None},
                      [], "off", True):
            with self.subTest(claim=claim):
                with self.assertRaises(tokens.TokenError) as caught:
                    tokens.verify(self.token(player=claim))
                self.assertIn("player", str(caught.exception))

    def test_a_bad_claim_is_a_401_at_sign_in(self):
        response = self.sign_in(player={"speed": "no"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "token")
        self.assertEqual(self.sign_in(player={"captions": "no"}).status_code, 401)


class SessionOptionsTests(ProgressTestCase):
    def test_the_session_keeps_the_options_and_the_frame_is_told_them(self):
        claim = {"speed": False, "stats": False, "captions": False, "quality": False, "pip": False,
                 "fullscreen": False, "seek": False}
        response = self.sign_in(player=claim)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["player"], offer(**{key: False for key in KEYS}))
        _identity, _context, player = sessions.load_session(body["session"])
        self.assertEqual(player, offer(**{key: False for key in KEYS}))

    def test_each_of_the_six_options_is_kept_on_its_own(self):
        for key in KEYS:
            with self.subTest(option=key):
                body = self.sign_in(sub=f"s-{key}", player={key: False}).json()
                self.assertEqual(body["player"], offer(**{key: False}))
                self.assertEqual(sessions.load_session(body["session"])[2], offer(**{key: False}))

    def test_a_session_without_the_claim_keeps_everything(self):
        body = self.sign_in(sub="7").json()
        self.assertEqual(body["player"], FULL)
        _identity, _context, player = sessions.load_session(body["session"])
        self.assertEqual(player, FULL)

    def test_a_session_from_before_the_options_keeps_everything(self):
        session, ana = self.person()
        old = sessions.issue(ana)  # made as the sessions were before the options: no "p" in it
        self.assertEqual(sessions.load_session(old)[2], FULL)
        self.assertEqual(sessions.load_with_context(old)[0], ana)

    def test_the_video_info_gives_the_frame_the_options_of_its_session(self):
        session, _ana = self.person(player={"speed": False, "fullscreen": False})
        url = reverse("integrations:media_info", args=[self.media.uid])
        info = self.client.get(url, headers={"Authorization": f"Bearer {session}"}).json()
        self.assertEqual(info["player"], offer(speed=False, fullscreen=False))
        # The page's address cannot choose them: a query asking for everything changes nothing.
        asked = self.client.get(url + "?speed=1&fullscreen=1", headers={"Authorization": f"Bearer {session}"}).json()
        self.assertEqual(asked["player"], offer(speed=False, fullscreen=False))


class LiveOptionsTests(IntegrationTestCase):
    def test_the_live_state_gives_the_player_options_of_the_session(self):
        session = self.sign_in(player={"speed": False, "pip": False}).json()["session"]
        url = reverse("integrations:live_state", args=[self.live.uid])
        state = self.client.get(url, headers={"Authorization": f"Bearer {session}"}).json()
        self.assertEqual(state["player"], offer(speed=False, pip=False))
        # Outside a school's session there is nothing to switch off.
        self.assertEqual(self.client.get(url).json()["player"], FULL)


class SeekTests(ProgressTestCase):
    """The claim's ``seek``: with false, a person may go back and watch again, but
    not pass the furthest point they played in this lesson. The player keeps that
    limit; the server says where the point is (GET progress, "reached") and what
    the school chose (the session, the video's info, the live's state)."""

    def test_seek_is_read_and_absent_means_allowed(self):
        self.assertTrue(tokens.verify(self.token()).player["seek"])
        self.assertTrue(tokens.verify(self.token(player={"speed": False})).player["seek"])
        self.assertFalse(tokens.verify(self.token(player={"seek": False})).player["seek"])

    def test_a_seek_that_is_not_a_boolean_is_a_401_at_sign_in(self):
        for claim in ({"seek": "no"}, {"seek": 0}, {"seek": None}):
            with self.subTest(claim=claim):
                response = self.sign_in(player=claim)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["code"], "token")

    def test_the_session_the_video_and_the_live_say_seek(self):
        body = self.sign_in(player={"seek": False}).json()
        self.assertIs(body["player"]["seek"], False)
        headers = {"Authorization": f"Bearer {body['session']}"}
        info = self.client.get(reverse("integrations:media_info", args=[self.media.uid]), headers=headers).json()
        self.assertIs(info["player"]["seek"], False)
        state = self.client.get(reverse("integrations:live_state", args=[self.live.uid]), headers=headers).json()
        self.assertIs(state["player"]["seek"], False)
        self.assertIs(self.sign_in().json()["player"]["seek"], True)

    def test_the_progress_says_how_far_the_person_played_in_this_lesson(self):
        from .models import VideoProgress

        lesson = "aula.Ab3dEf-_0123456789xyzQ"
        session, ana = self.person(player={"seek": False}, ctx=lesson)
        url = reverse("integrations:media_progress", args=[self.media.uid])
        headers = {"Authorization": f"Bearer {session}"}
        self.assertEqual(self.client.get(url, headers=headers).json()["reached"], 0.0)
        VideoProgress.objects.create(identity=ana, media=self.media, context=lesson,
                                     ranges=[[0, 5], [10, 20]], seconds=15, position=20, duration=100)
        # Another lesson's progress, and the video itself, are not this lesson's.
        VideoProgress.objects.create(identity=ana, media=self.media, context="", ranges=[[0, 90]],
                                     seconds=90, position=90, duration=100)
        self.assertEqual(self.client.get(url, headers=headers).json()["reached"], 20.0)
