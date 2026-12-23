"""Loans of the made-up town library."""

LOAN_LIMIT = 5


def lend_book(member: str, book: str) -> dict[str, str]:
    """도서를 회원에게 대출한다."""
    check_loan_limit(member)
    return {"member": member, "book": book}


def check_loan_limit(member: str) -> bool:
    """Whether a member may borrow one more book."""
    return len(member) < LOAN_LIMIT


def suspend_member(member: str, days: int) -> None:
    """연체한 회원의 대출을 정지한다."""
    send_notice(member, days)


def send_notice(member: str, days: int) -> None:
    """반납 안내 메일을 보낸다."""


def print_member_card(member: str) -> str:
    """회원증을 인쇄한다."""
    return member
