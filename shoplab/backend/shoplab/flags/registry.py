"""Every flag ShopLab knows.

Shop code uses only the ID. The description says what the bug is, so it stays here and
in shoplab/bugs/, which Rootproof's tools must never show to an investigating agent.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Flag:
    id: str
    description: str
    # False until the bug's code exists. Such a flag can't be switched on, because
    # that would look like a working switch while changing nothing.
    planted: bool


FLAGS = {
    flag.id: flag
    for flag in [
        Flag("B000", "Wiring check, not a bug: shows a notice on the storefront", True),
        Flag("B001", "Payment timeout leaves the order pending", False),
        Flag("B002", "Checkout button disabled below 400 px width", False),
        Flag("B003", "Coupon typed in lowercase is rejected", False),
        Flag("B004", "Cart total wrong when a quantity is above 9", False),
        Flag("B005", "Names with an apostrophe cannot place orders", False),
    ]
}
