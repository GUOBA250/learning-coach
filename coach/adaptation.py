"""Bounded, course-specific teaching decisions tied to observed student turns."""

from datetime import datetime, timezone

from packages.bridge.bridge import FINISH, PAUSE, user_text

from .common import limits
from .continuity import cached
from .workflow import lock


def instruction(data):
    return (
        f"新课先用一个例子搭起理解，复练先看实答。确有缺口时说明补这个前置能解决哪一步，补完回原题验证。"
        f"连续 {data['hint_rounds']} 次仍依赖提示，撤掉提示改用更小的独立步骤。"
        f"连续 {data['stalled_rounds']} 次补充无改善，或确认只剩 {data['reserve_minutes']} 分钟及以下时，"
        "收束并记录具体卡点与下次入口，不加新内容。本人疲劳或要求休息立即停。"
        "只按已知剩余时间行动。无法确定时间时不猜测，等待学员主动结束或保存断点。"
    )


def decide(task, history, current):
    """No decision here can grade, end the lesson or send a message."""
    thresholds = limits(task.get("support"))
    item = current["item"]
    chain = [h for h in history if h["item"] == item] + [current]
    stalled = 0
    hints = 0
    for step in reversed(chain):
        if step["outcome"] != "unchanged":
            break
        stalled += 1
    for step in reversed(chain):
        if not step["assisted"] or step["outcome"] == "resolved":
            break
        hints += 1
    if current["fatigued"] or current["remaining"] <= thresholds["reserve_minutes"]:
        action = "pause"
    elif task["mode"] == "independent":
        action = "record_only"
    elif stalled >= thresholds["stalled_rounds"]:
        action = "handoff_gap"
    elif current["outcome"] in {"improved", "resolved"}:
        action = "return_to_question"
    elif hints >= thresholds["hint_rounds"]:
        action = "fade_support"
    elif stalled:
        action = "change_example"
    else:
        action = "prerequisite"
    return dict(action=action, stalled=stalled, consecutive_hints=hints, grade=None)


def observe(
    room,
    segment_id,
    turn_id,
    item,
    outcome,
    remaining,
    *,
    gap="",
    assisted=False,
    fatigued=False,
):
    """A local observer supplies a factual reading of an already synced answer."""
    if (
        outcome not in {"gap", "improved", "unchanged", "resolved"}
        or type(remaining) is not int
        or type(assisted) is not bool
        or type(fatigued) is not bool
        or not isinstance(gap, str)
        or len(gap) > 400
        or (outcome != "resolved" and not gap.strip())
    ):
        raise ValueError("incomplete teaching observation")
    with lock(room.home):
        state = room.read(segment_id)
        task = state["task"]
        if state["status"] not in {
            "delivered",
            "checkpoint",
            "finish",
            "imported",
        } or item not in {q["id"] for q in task["items"]}:
            raise ValueError("not a known lesson item")
        turns = list(reversed(cached(room.journal, state)))[1:]
        order = {
            t["id"]: i
            for i, t in enumerate(turns)
            if user_text(t).strip()
            and user_text(t).strip() not in PAUSE | FINISH
            and not user_text(t).startswith("LC_REPLY ")
        }
        if (
            turn_id not in order
            or not 0 <= remaining <= task["minutes"]
            or (assisted and task["mode"] == "independent")
        ):
            raise ValueError("invalid observation source")
        observation = dict(
            turn_id=turn_id,
            item=item,
            outcome=outcome,
            gap=gap,
            assisted=assisted,
            fatigued=fatigued,
            remaining=remaining,
        )
        history = state.setdefault("observations", [])
        for previous in history:
            if (previous["turn_id"], previous["item"]) == (turn_id, item):
                if any(previous[key] != value for key, value in observation.items()):
                    raise ValueError("conflicting observation")
                return previous
        if history and (
            order[history[-1]["turn_id"]] > order[turn_id]
            or history[-1]["remaining"] < remaining
        ):
            raise ValueError("out of order observation")
        observation.update(
            decision=decide(task, history, observation),
            at=datetime.now(timezone.utc).isoformat(),
        )
        history.append(observation)
        room.save(state)
        return observation
