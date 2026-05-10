from pydantic_settings import BaseSettings


class LinkedInSettings(BaseSettings):
    linkedin_client_id: str = ""
    linkedin_client_secret: str = ""
    linkedin_redirect_uri: str = "http://localhost:8025/auth/callback"
    linkedin_data_dir: str = "/data"

    linkedin_api_version: str = "202504"
    linkedin_api_base_url: str = "https://api.linkedin.com"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = LinkedInSettings()
