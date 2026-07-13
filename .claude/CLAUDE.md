# Git Identity
- When making git commits, always use my global identity instead of claude-authored such as `--author="claude <claude@noreply>"`. This applies to all git commit commands.

# General Coding Convention
- The stringdoc / comment / annotation must either follow below format or follow its majority style from its existing code, e.g. first letter capitalized/small, special pattern to break code blocks etc.

    - Use google style for the docstring of large function/class, e.g.
    ```
    def fetch_user_data(user_id: int, include_deleted: bool = False) -> dict:
        """Fetch profile data for a specific user from the database.

        Args:
            user_id (int): The unique identifier of the target user.
            include_deleted (bool): If True, returns records marked as deleted.

        Returns:
            dict: A dictionary containing user record fields.

        Raises:
            ValueError: If user_id is negative.
        """
    ```
    - Use compact docstring for small function, e.g.
    ```
    def get_version():
        """Return the current application semantic version string."""

    ```
    - Use block comments or inline comments and action Items (TODOs) only to express the operation logic/function/concerns. Do not add comments about a one-time bug-fixing unless it is necessary to let reviewers be aware.


## Imported Claude Cowork project instructions

https://www.qwencloud.com/challenge/hackathon