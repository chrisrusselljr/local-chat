"""A checklist the model writes for bigger jobs, and ticks off as it goes."""

from __future__ import annotations

from . import Action, Context, Tool, ToolError


def make_plan(context: Context, steps: list) -> Action:
    steps = [str(step).replace("`", "").strip()[:120] for step in steps]
    steps = [step for step in steps if step]
    if not 2 <= len(steps) <= 10:
        raise ToolError("A plan has 2 to 10 steps.")

    def run() -> str:
        context.plan[:] = [{"text": step, "done": False} for step in steps]
        return "The user can see the plan. Start with step 1."

    return Action("Made a plan", run)


def finish_step(context: Context, step: int) -> Action:
    if not 1 <= step <= len(context.plan):
        raise ToolError(f"There is no step {step} in the plan.")

    def run() -> str:
        context.plan[step - 1]["done"] = True
        left = [str(n) for n, item in enumerate(context.plan, 1) if not item["done"]]
        return f"Steps left: {', '.join(left)}." if left else "Every step is done."

    return Action(f"Finished step {step}", run)


TOOLS = [
    Tool(
        "make_plan",
        "Show the user a short checklist before a job that needs three or more "
        "distinct steps. Not for questions or small changes.",
        {
            "steps": {
                "type": "array",
                "items": {"type": "string"},
                "description": "2 to 10 short steps, each starting with a verb",
            }
        },
        make_plan,
        required=("steps",),
    ),
    Tool(
        "finish_step",
        "Tick off a plan step, counting from 1. Call it together with the next "
        "step's first tool call to save time.",
        {"step": {"type": "integer"}},
        finish_step,
        required=("step",),
    ),
]
NAMES = {tool.name for tool in TOOLS}
