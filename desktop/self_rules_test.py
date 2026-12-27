"""The part of self_test.py that is run by itself: what a rule of Fixer's own stopped, and trying it again."""
import os

os.environ["FIXER_SELF_PART"] = "rules"
import self_test  # noqa: E402,F401  (runs its part and ends the process)
