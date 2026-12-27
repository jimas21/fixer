"""The part of self_test.py that is run by itself: his yes, and that no yes counts for a question whose words have not reached the phone."""
import os

os.environ["FIXER_SELF_PART"] = "yes"
import self_test  # noqa: E402,F401  (runs its part and ends the process)
