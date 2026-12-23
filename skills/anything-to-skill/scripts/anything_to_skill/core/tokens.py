def count(text: str) -> int:
    # chars/4: cheap, consistent, enough for budgeting
    return (len(text) + 3) // 4
