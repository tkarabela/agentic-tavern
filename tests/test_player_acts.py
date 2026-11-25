"""TASK-004: the player's open acts are engine state, nobody carries them out for the player, the player is not moved
or stripped of their things, and what they hold goes with them (EXP-034's cases)."""

from agentic_tavern.game import planner_checks as PC
from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import Materiality, PendingKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    Adjudication,
    BeatSheet,
    CarriedItem,
    PendingAct,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.world import PENDING_TURNS, holding, open_acts, set_pending

# the conftest game: player Kael at the Bar; Lucy and Maine present, Kiwi not


def _asks(game, act="open the lid of the case", kind=PendingKind.ASKED, **kw) -> PlayerAction:
    action = PlayerAction(
        summary="Kael asks to hold the case",
        speech="May I hold it for one minute? I'll only open the lid.",
        pending_acts=[PendingAct(act=act, kind=kind)],
        **kw,
    )
    set_pending(game, action)
    return action


def test_open_acts_are_kept_with_their_turn_and_lapse(game):
    game.turn = 5
    _asks(game)
    assert [(a.act, a.kind, a.turn) for a in game.pending_acts] == [
        ("open the lid of the case", "asked", 5)
    ]
    # still open next turn: it keeps the turn it was put; a new one gets this turn
    game.turn = 6
    set_pending(
        game,
        PlayerAction(
            summary="x",
            pending_acts=[
                PendingAct(act="Open the lid of the case ", kind=PendingKind.ASKED),
                PendingAct(act="leave", kind=PendingKind.CONDITIONAL, condition="if he lies"),
            ],
        ),
    )
    assert [(a.act, a.turn) for a in game.pending_acts] == [
        ("Open the lid of the case", 5),
        ("leave", 6),
    ]
    assert [a.act for a in open_acts(game, before=6)] == ["Open the lid of the case"]
    # the interpreter leaves out what the player did: it is gone; an old one lapses
    game.turn = 5 + PENDING_TURNS
    assert [a.act for a in open_acts(game)] == ["leave"]
    set_pending(game, PlayerAction(summary="x"))
    assert game.pending_acts == []


def test_the_prompts_show_the_open_acts(game):
    game.turn = 3
    action = _asks(game)
    adjudicator = P.adjudicator_user(game, action, {})
    assert "THE PLAYER'S OPEN ACTS" in adjudicator
    assert "- open the lid of the case (asked, turn 3)" in adjudicator
    assert '"pending_acts"' not in adjudicator  # shown once, in its own block
    assert "OPEN ACTS" not in P.interpreter_user(game, "hm")  # this turn's are not "earlier" yet
    game.turn = 4
    assert "- open the lid of the case (asked, turn 3)" in P.interpreter_user(game, "hm")
    game.pending_acts = []
    assert "OPEN ACTS" not in P.adjudicator_user(game, action, {})


def test_an_open_act_carried_out_is_a_problem(game):
    # Katya pbase t15: "May I hold it? I'll only open the lid" became him opening it
    action = _asks(game)
    done = Adjudication(
        accepted_events=[
            AcceptedEvent(
                description="Kael opens the lid of the little case and looks at the board",
                actor_ids=["player"],
            )
        ],
        beat_sheet=BeatSheet(outcome="The lid of the case opens under your thumb."),
    )
    problems = PC.adjudication_problems(game, {}, done, action)
    assert len(problems) == 1
    assert "accepted_events[0] and beat_sheet.outcome carry out" in problems[0]
    assert "only asked leave for" in problems[0]
    # naming the act to refuse it is not doing it
    refused = Adjudication(
        accepted_events=[
            AcceptedEvent(
                description="Lucy refuses to let Kael open the lid of the case", actor_ids=["lucy"]
            )
        ]
    )
    assert PC.adjudication_problems(game, {}, refused, action) == []
    answered = Adjudication(
        accepted_events=[
            AcceptedEvent(description="Lucy holds the case out to Kael", actor_ids=["lucy"])
        ],
        beat_sheet=BeatSheet(outcome="Lucy lets you take the case; it is in your hands."),
    )
    assert PC.adjudication_problems(game, {}, answered, action) == []


def test_moving_a_player_who_stays_is_a_problem(game):
    # Leo g31c t26: she asked for an address; the group left the morgue
    stays = PlayerAction(summary="Kael asks where Doyle lodged", speech="Where did he lodge?")
    res = Adjudication(scene_update=SceneUpdate(location="Outside the bar"))
    problems = PC.adjudication_problems(game, {}, res, stays)
    assert len(problems) == 1
    assert "moves the player to 'Outside the bar'" in problems[0]
    leaves = PlayerAction(summary="Kael walks out", leaves_scene=True)
    assert PC.adjudication_problems(game, {}, res, leaves) == []
    changes = PlayerAction(summary="Kael goes", materiality=Materiality.SCENE_CHANGE)
    assert PC.adjudication_problems(game, {}, res, changes) == []
    assert PC.adjudication_problems(game, {}, Adjudication(), stays) == []
    # their own stated act takes them there (EXP-062, Thistle g31 t9: "enters the room", leaves_scene false)
    enters = PlayerAction(
        summary="Kael goes", physical_actions=["enters the room and looks at the desk"]
    )
    assert PC.adjudication_problems(game, {}, res, enters) == []
    # ... but a step on the stairs is not leaving (EXP-062, Katya pbase t35, Leo g31c t28)
    steps = PlayerAction(
        summary="x", physical_actions=["takes the first step down", "climbs the stoop"]
    )
    assert len(PC.adjudication_problems(game, {}, res, steps)) == 1


# TASK-038: the interpreter's record of inputs on which the adjudicator moved the player. The player's own moves
# (EXP-071.F3's refusals, and the held-out games of EXP-072) ...
PLAYER_MOVES = [
    (
        ["Tests the third rung with her boot", "Follows Ivo down the ladder into the service run"],
        "",
    ),
    (["steps back from the open chase", "starts for the ladder up to the hatch"], ""),
    (
        [
            "climbs the ladder up to the cargo junction, testing the rungs",
            "goes straight to the terminal",
        ],
        "",
    ),
    (["crouches down to DOT", "follows DOT toward wherever the power is coming from"], "Lead on."),
    (["stands and walks on toward the amber terminal"], ""),
    (["Keeps walking without stopping toward the junction"], ""),
    (["walks on beside Abara toward the junction and the turn for Airlock C"], ""),
    (["Falls in on Abara's shoulder and walks back toward Airlock C"], ""),
    (
        ["takes Marrin's arm", "glances up at the green door"],
        "Lead on, Mr. Marrin. I'll be the quiet widow.",
    ),
    (["Steps over the ice inside the cold room", "Keeps her hand on Marrin's arm"], ""),
    ([], "The page stays with her. Take us to Mercer Street now, before the fires are lit."),
    (["Crosses the velvet rope into the warm red room, heels quiet on the boards"], ""),
    (["Moves ahead of Adelaide toward the library, laying a trail of frost"], ""),
    (["drift into the dressing room"], ""),
    (["falls into step beside Marrin under the umbrella"], ""),
    (["steps past Marrin into the room"], ""),
    (["Goes downstairs to the front door"], ""),
    (["enters the room and looks at the desk"], ""),  # EXP-062, Thistle g31 t9
]
# ... and the railroads EXP-034's and EXP-062's readers marked "moved", which stay refused, with a few gestures
NOT_MOVES = [
    (["takes the first step down the back stairs, torch switched off"], ""),  # Katya pbase t35
    (["finds the number and climbs the stoop", "knocks firmly on the door"], ""),  # Leo g31c t28
    (["Steps onto the humming stone, steadying herself with the lamp"], ""),  # Thistle g31c t16
    (
        ["stands up", "lowers the van off the jack", "moves to return Mr. Gong's jack"],
        "",
    ),  # SOLSTICE t18
    (["Stops walking", "Looks toward the pale glint in the brush"], ""),  # Thistle g31 t13
    (
        ["straightens up", "draws a breath through her teeth"],
        "Where did Doyle lodge, Lieutenant?",
    ),  # Leo t26
    (["hops into Gloria's driver seat", "turns the key in the ignition"], ""),  # SOLSTICE pfix t19
    (
        ["takes Marrin's arm as agreed", "glances at the shut florist's window"],
        "",
    ),  # EXP-071 leo-p1 T8
    (["turns the jet mourning ring once on her finger"], ""),  # EXP-071 leo-d1 T11, a stale place
    (
        [],
        "Thank you for the tea, ship. We'll be back to Airlock C first.",
    ),  # orison-d2 T12, announced
    (["At the airlock ring, runs her glove along the seal"], ""),
    (["follows his gaze to the door"], ""),
    (["turns her head toward the sound"], ""),
    (["crosses her arms over her chest"], ""),
    (["Drifts the candle flame toward the bookshelves"], ""),
    (["refuses to follow Hollis out"], ""),
    (["steps up to the studio door"], ""),
]


def test_the_players_own_moves_are_theirs(game):
    res = Adjudication(scene_update=SceneUpdate(location="Outside the bar"))
    for acts, speech in PLAYER_MOVES:
        action = PlayerAction(summary="x", physical_actions=acts, speech=speech)
        assert PC.player_goes(action), (acts, speech)
        assert PC.adjudication_problems(game, {}, res, action) == [], (acts, speech)
    for acts, speech in NOT_MOVES:
        action = PlayerAction(summary="x", physical_actions=acts, speech=speech)
        assert not PC.player_goes(action), (acts, speech)
        problems = PC.adjudication_problems(game, {}, res, action)
        assert len(problems) == 1, (acts, speech)
        assert "has not left" in problems[0]


def test_a_loss_the_player_did_not_state_is_a_problem_and_is_undone(game):
    game.inventory = [
        CarriedItem(id="i1", name="a brass room key on a heavy fob"),
        CarriedItem(id="i2", name="charcoal pencils and a rubbing stone"),
    ]
    action = PlayerAction(
        summary="Kael sets one pencil on the ledge as an offering",
        physical_actions=["set one graphite pencil on the ledge"],
    )
    res = Adjudication(scene_update=SceneUpdate(player_loses=["i1", "i2"]))
    problems = PC.adjudication_problems(game, {}, res, action)
    assert len(problems) == 1
    assert "takes 'a brass room key on a heavy fob' (i1)" in problems[0]
    assert PC.fix_belongings(game, res, action) == [
        "kept carried: i1 (the player did not part with it)"
    ]
    assert res.scene_update.player_loses == ["i2"]
    assert PC.fix_belongings(game, res, action) == []
    assert PC.fix_belongings(game, res, None) == []


def test_what_the_player_holds_goes_with_them_and_open_acts_end_with_the_scene(game):
    assert holding("in hand")
    assert holding("held to his ear")
    assert holding("tucked under her arm")
    assert not holding("open on the desk")
    assert not holding("")
    game.turn = 2
    action = _asks(game, act="climb to the fourth floor", kind=PendingKind.PROPOSED)
    game.inventory = [
        CarriedItem(id="i1", name="an oyster basket", state="held in front of him"),
        CarriedItem(id="i2", name="a ledger", state="open on the bar"),
    ]
    commit(game, {}, Adjudication(scene_update=SceneUpdate(location="the stairwell")), action)
    assert [i.state for i in game.inventory] == ["held in front of him", ""]
    assert game.pending_acts  # the scene goes on
    commit(game, {}, Adjudication(scene_closed=True, scene_summary="They went up."), action)
    assert game.inventory[0].state == "held in front of him"
    assert game.pending_acts == []
