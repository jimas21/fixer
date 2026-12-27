"""The part of self_test.py that is run by itself: what makes a change ask, going back, packages and services."""
import os

os.environ["FIXER_SELF_PART"] = "more"
import self_test  # noqa: E402,F401  (runs its part and ends the process)
