"""The reviewer, unchanged, except that a stand-in answers its AI questions: every check passes. So only the
deterministic parts decide, which is what the trial tests. Used in place of main.py by trial.py."""
import main


class StandInAI:
    answered, provider = True, "anthropic"

    def security_review(self, prompt, change):
        return {"decision": "pass", "reason": "Trial: no AI was asked."}

    def review_pages(self, prompt, handbooks, change):
        return {(book, page): {"applies": True, "score": 5, "points": []} for book, pages in handbooks.items() for page in pages}

    def credit(self):
        return "in a trial, by a stand-in"

    def finish(self):
        pass


def choose_key(self, change):
    self.ai = StandInAI()
    return True


main.Reviewer.choose_key = choose_key
main.main()
