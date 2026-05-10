"""Meta (Facebook) Ads tools backed by Nango proxy.

Each tool wraps a Meta Graph API endpoint, routing the call through the
Nango proxy so that OAuth token management is handled entirely by Nango.

API version: v24.0 (Meta Graph API).
"""

import base64
import json
from typing import Any, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.utils.logger import get_logger
from app.utils.nango_client import NangoProxyClient

logger = get_logger(__name__)

PROVIDER_CONFIG_KEY = "facebook"
_API = "v24.0"

_ZERO_DECIMAL_CURRENCIES = {
    "BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA",
    "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
}


def _cents_to_currency(amount: Any, currency: str) -> str:
    try:
        amount_int = int(amount)
    except (TypeError, ValueError):
        return str(amount)
    if currency.upper() in _ZERO_DECIMAL_CURRENCIES:
        return str(amount_int)
    return f"{amount_int / 100:.2f}"


def _normalize_monetary(account: dict) -> dict:
    currency = account.get("currency", "USD")
    for field in ("amount_spent", "balance"):
        if field in account:
            account[field] = _cents_to_currency(account[field], currency)
    return account


def _ensure_act_prefix(account_id: str) -> str:
    if not account_id.startswith("act_"):
        return f"act_{account_id}"
    return account_id


def _json_str(val: Any) -> str:
    """JSON-stringify dicts/lists for Meta API query parameters."""
    if isinstance(val, (dict, list)):
        return json.dumps(val)
    return str(val)


async def _meta_post(
    client: NangoProxyClient,
    endpoint: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    """POST mutation to the Meta Graph API through Nango.

    Sends form-like data as query params, JSON-stringifying complex values.
    """
    params: dict[str, Any] = {}
    for k, v in data.items():
        if v is None:
            continue
        if isinstance(v, (dict, list)):
            params[k] = json.dumps(v)
        elif isinstance(v, bool):
            params[k] = "true" if v else "false"
        else:
            params[k] = str(v)
    return await client.post(f"{_API}/{endpoint}", params=params)


# ---------------------------------------------------------------------------
# Pydantic input schemas
# ---------------------------------------------------------------------------

# -- Accounts --

class GetAdAccountsInput(BaseModel):
    user_id: str = Field(default="me", description="Meta user ID or 'me'")
    limit: int = Field(default=200, description="Max accounts to return")


class GetAccountInfoInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID (act_XXXXXXXXX)")


# -- Campaigns --

class GetCampaignsInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID (act_XXXXXXXXX)")
    limit: int = Field(default=10, description="Max campaigns to return")
    status_filter: Optional[str] = Field(default=None, description="Filter by effective status (ACTIVE, PAUSED, ARCHIVED)")
    objective_filter: Optional[str] = Field(default=None, description="Filter by objective (OUTCOME_AWARENESS, OUTCOME_TRAFFIC, etc.)")
    after: Optional[str] = Field(default=None, description="Pagination cursor")


class GetCampaignDetailsInput(BaseModel):
    campaign_id: str = Field(..., description="Campaign ID")


class CreateCampaignInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID (act_XXXXXXXXX)")
    name: str = Field(..., description="Campaign name")
    objective: str = Field(..., description="Objective: OUTCOME_AWARENESS, OUTCOME_TRAFFIC, OUTCOME_ENGAGEMENT, OUTCOME_LEADS, OUTCOME_SALES, OUTCOME_APP_PROMOTION")
    status: str = Field(default="PAUSED", description="Initial status")
    special_ad_categories: Optional[list[str]] = Field(default=None, description="Special ad categories if applicable")
    daily_budget: Optional[int] = Field(default=None, description="Daily budget in cents")
    lifetime_budget: Optional[int] = Field(default=None, description="Lifetime budget in cents")
    buying_type: Optional[str] = Field(default=None, description="Buying type (e.g. AUCTION)")
    bid_strategy: Optional[str] = Field(default=None, description="Bid strategy")
    use_adset_level_budgets: bool = Field(default=False, description="Use ad-set-level budgets instead of campaign-level")


class UpdateCampaignInput(BaseModel):
    campaign_id: str = Field(..., description="Campaign ID to update")
    name: Optional[str] = Field(default=None, description="New name")
    status: Optional[str] = Field(default=None, description="New status (ACTIVE, PAUSED)")
    daily_budget: Optional[int] = Field(default=None, description="New daily budget in cents")
    lifetime_budget: Optional[int] = Field(default=None, description="New lifetime budget in cents")
    bid_strategy: Optional[str] = Field(default=None, description="New bid strategy")


# -- Ad Sets --

class GetAdSetsInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID (act_XXXXXXXXX)")
    limit: int = Field(default=10, description="Max ad sets to return")
    campaign_id: Optional[str] = Field(default=None, description="Filter by campaign ID")


class GetAdSetDetailsInput(BaseModel):
    adset_id: str = Field(..., description="Ad set ID")


class CreateAdSetInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID")
    campaign_id: str = Field(..., description="Parent campaign ID")
    name: str = Field(..., description="Ad set name")
    optimization_goal: str = Field(..., description="Optimization goal (LINK_CLICKS, REACH, CONVERSIONS, etc.)")
    billing_event: str = Field(..., description="How you're charged (IMPRESSIONS, LINK_CLICKS)")
    status: str = Field(default="PAUSED", description="Initial status")
    daily_budget: Optional[int] = Field(default=None, description="Daily budget in cents")
    lifetime_budget: Optional[int] = Field(default=None, description="Lifetime budget in cents")
    targeting: Optional[dict[str, Any]] = Field(default=None, description="Targeting specs (age, location, interests)")
    bid_amount: Optional[int] = Field(default=None, description="Bid amount in cents")
    bid_strategy: Optional[str] = Field(default=None, description="Bid strategy")
    start_time: Optional[str] = Field(default=None, description="Start time ISO 8601")
    end_time: Optional[str] = Field(default=None, description="End time ISO 8601")
    destination_type: Optional[str] = Field(default=None, description="Destination type (WEBSITE, WHATSAPP, etc.)")
    promoted_object: Optional[dict[str, Any]] = Field(default=None, description="Promoted object for app campaigns")
    is_dynamic_creative: Optional[bool] = Field(default=None, description="Enable Dynamic Creative")


class UpdateAdSetInput(BaseModel):
    adset_id: str = Field(..., description="Ad set ID")
    status: Optional[str] = Field(default=None, description="New status")
    targeting: Optional[dict[str, Any]] = Field(default=None, description="New targeting specs")
    daily_budget: Optional[int] = Field(default=None, description="New daily budget in cents")
    lifetime_budget: Optional[int] = Field(default=None, description="New lifetime budget in cents")
    bid_amount: Optional[int] = Field(default=None, description="New bid amount in cents")
    bid_strategy: Optional[str] = Field(default=None, description="New bid strategy")
    optimization_goal: Optional[str] = Field(default=None, description="New optimization goal")
    frequency_control_specs: Optional[list[dict[str, Any]]] = Field(default=None, description="Frequency caps")
    is_dynamic_creative: Optional[bool] = Field(default=None, description="Enable/disable Dynamic Creative")


# -- Ads --

class GetAdsInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID")
    limit: int = Field(default=10, description="Max ads to return")
    campaign_id: Optional[str] = Field(default=None, description="Filter by campaign ID")
    adset_id: Optional[str] = Field(default=None, description="Filter by ad set ID")


class GetAdDetailsInput(BaseModel):
    ad_id: str = Field(..., description="Ad ID")


class CreateAdInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID")
    name: str = Field(..., description="Ad name")
    adset_id: str = Field(..., description="Ad set ID")
    creative_id: str = Field(..., description="Creative ID to use")
    status: str = Field(default="PAUSED", description="Initial status")
    bid_amount: Optional[int] = Field(default=None, description="Bid amount in cents")
    tracking_specs: Optional[list[dict[str, Any]]] = Field(default=None, description="Tracking specs for pixel events")


class UpdateAdInput(BaseModel):
    ad_id: str = Field(..., description="Ad ID")
    status: Optional[str] = Field(default=None, description="New status")
    bid_amount: Optional[int] = Field(default=None, description="New bid amount in cents")
    creative_id: Optional[str] = Field(default=None, description="New creative ID")
    tracking_specs: Optional[list[dict[str, Any]]] = Field(default=None, description="New tracking specs")


# -- Creatives --

class GetCreativeDetailsInput(BaseModel):
    creative_id: str = Field(..., description="Creative ID")


class GetAdCreativesInput(BaseModel):
    ad_id: str = Field(..., description="Ad ID")


class CreateAdCreativeInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID")
    name: Optional[str] = Field(default=None, description="Creative name")
    page_id: Optional[str] = Field(default=None, description="Facebook Page ID")
    link_url: Optional[str] = Field(default=None, description="Destination URL")
    image_hash: Optional[str] = Field(default=None, description="Single uploaded image hash")
    image_hashes: Optional[list[str]] = Field(default=None, description="Multiple image hashes for FLEX creatives (max 10)")
    video_id: Optional[str] = Field(default=None, description="Video ID for video creatives")
    thumbnail_url: Optional[str] = Field(default=None, description="Thumbnail URL for video creatives")
    message: Optional[str] = Field(default=None, description="Ad copy text")
    headline: Optional[str] = Field(default=None, description="Headline text")
    description: Optional[str] = Field(default=None, description="Description text")
    call_to_action_type: Optional[str] = Field(default=None, description="CTA type (LEARN_MORE, SIGN_UP, SHOP_NOW)")
    optimization_type: Optional[str] = Field(default=None, description="Set to DEGREES_OF_FREEDOM for Advantage+ creatives")
    instagram_actor_id: Optional[str] = Field(default=None, description="Instagram account ID for placements")
    lead_gen_form_id: Optional[str] = Field(default=None, description="Lead gen form ID")


class UpdateAdCreativeInput(BaseModel):
    creative_id: str = Field(..., description="Creative ID to update")
    name: Optional[str] = Field(default=None, description="New creative name")


class UploadAdImageInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID")
    image_url: Optional[str] = Field(default=None, description="URL of image to upload")
    file: Optional[str] = Field(default=None, description="Base64 or data-URL encoded image")
    name: Optional[str] = Field(default=None, description="Image name")


class GetAdImageInput(BaseModel):
    ad_id: str = Field(..., description="Ad ID to get image for")


# -- Pages --

class GetAccountPagesInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID or 'me' for personal pages")


class SearchPagesByNameInput(BaseModel):
    account_id: str = Field(..., description="Ad account ID")
    search_term: Optional[str] = Field(default=None, description="Search term to filter pages by name")


# -- Insights --

class GetInsightsInput(BaseModel):
    object_id: str = Field(..., description="Campaign, ad set, ad, or account ID")
    time_range: Optional[str] = Field(default="maximum", description="Date preset (last_7d, last_30d, maximum, etc.) or JSON dict with since/until")
    breakdown: Optional[str] = Field(default=None, description="Breakdown dimension (age, gender, country, device_platform, etc.)")
    level: str = Field(default="ad", description="Aggregation level (ad, adset, campaign, account)")
    limit: int = Field(default=25, description="Max results per page")
    after: Optional[str] = Field(default=None, description="Pagination cursor")
    compact: bool = Field(default=False, description="Strip redundant action-type duplicates")


# -- Targeting --

class SearchInterestsInput(BaseModel):
    query: str = Field(..., description="Interest search term (e.g. baseball, cooking)")
    limit: int = Field(default=25, description="Max results")


class GetInterestSuggestionsInput(BaseModel):
    interest_list: list[str] = Field(..., description="List of interest names to get suggestions for")
    limit: int = Field(default=25, description="Max suggestions")


class EstimateAudienceSizeInput(BaseModel):
    account_id: Optional[str] = Field(default=None, description="Ad account ID for comprehensive estimation")
    targeting: Optional[dict[str, Any]] = Field(default=None, description="Targeting spec (age, geo, interests)")
    optimization_goal: str = Field(default="REACH", description="Optimization goal for estimation")
    interest_list: Optional[list[str]] = Field(default=None, description="Interest names for simple validation")
    interest_fbid_list: Optional[list[str]] = Field(default=None, description="Interest IDs for simple validation")


class SearchBehaviorsInput(BaseModel):
    limit: int = Field(default=50, description="Max results")


class SearchDemographicsInput(BaseModel):
    demographic_class: str = Field(default="demographics", description="Type: demographics, life_events, industries, income, family_statuses, user_device, user_os")
    limit: int = Field(default=50, description="Max results")


class SearchGeoLocationsInput(BaseModel):
    query: str = Field(..., description="Location search term (e.g. New York, Japan)")
    location_types: Optional[list[str]] = Field(default=None, description="Types: country, region, city, zip, geo_market")
    limit: int = Field(default=25, description="Max results")


# -- Budget Schedules --

class CreateBudgetScheduleInput(BaseModel):
    campaign_id: str = Field(..., description="Campaign ID")
    budget_value: int = Field(..., description="Budget increase amount")
    budget_value_type: str = Field(..., description="ABSOLUTE or MULTIPLIER")
    time_start: int = Field(..., description="Start Unix timestamp")
    time_end: int = Field(..., description="End Unix timestamp")


# -- Ads Library --

class SearchAdsArchiveInput(BaseModel):
    search_terms: str = Field(..., description="Search query for ads")
    ad_reached_countries: list[str] = Field(..., description="Country codes (e.g. ['US', 'GB'])")
    ad_type: str = Field(default="ALL", description="Ad type: ALL, POLITICAL_AND_ISSUE_ADS, HOUSING_ADS")
    limit: int = Field(default=25, description="Max results")


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

# -- Accounts --

def _make_get_ad_accounts(client: NangoProxyClient) -> StructuredTool:
    async def _run(user_id: str = "me", limit: int = 200) -> str:
        params = {
            "fields": "id,name,account_id,account_status,amount_spent,balance,currency,age,business_city,business_country_code",
            "limit": limit,
        }
        data = await client.get(f"{_API}/{user_id}/adaccounts", params=params)
        if "data" in data:
            data["data"] = [_normalize_monetary(a) for a in data["data"]]
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_ad_accounts",
        description="List ad accounts accessible to the authenticated user.",
        args_schema=GetAdAccountsInput,
    )


def _make_get_account_info(client: NangoProxyClient) -> StructuredTool:
    async def _run(account_id: str = "") -> str:
        account_id = _ensure_act_prefix(account_id)
        params = {
            "fields": "id,name,account_id,account_status,amount_spent,balance,currency,age,business_city,business_country_code,timezone_name",
        }
        data = await client.get(f"{_API}/{account_id}", params=params)
        _normalize_monetary(data)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_account_info",
        description="Get detailed information about a specific ad account.",
        args_schema=GetAccountInfoInput,
    )


# -- Campaigns --

def _make_get_campaigns(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        limit: int = 10,
        status_filter: Optional[str] = None,
        objective_filter: Optional[str] = None,
        after: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {
            "fields": "id,name,objective,status,daily_budget,lifetime_budget,buying_type,start_time,stop_time,created_time,updated_time,bid_strategy",
            "limit": limit,
        }
        if status_filter:
            params["effective_status"] = json.dumps([status_filter])
        if objective_filter:
            params["filtering"] = json.dumps([{"field": "objective", "operator": "IN", "value": [objective_filter]}])
        if after:
            params["after"] = after
        data = await client.get(f"{_API}/{account_id}/campaigns", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_campaigns",
        description="List campaigns for an ad account with optional status/objective filtering.",
        args_schema=GetCampaignsInput,
    )


def _make_get_campaign_details(client: NangoProxyClient) -> StructuredTool:
    async def _run(campaign_id: str = "") -> str:
        params = {
            "fields": "id,name,objective,status,daily_budget,lifetime_budget,buying_type,start_time,stop_time,created_time,updated_time,bid_strategy,special_ad_categories,budget_remaining,configured_status",
        }
        data = await client.get(f"{_API}/{campaign_id}", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_campaign_details",
        description="Get full details for a single campaign.",
        args_schema=GetCampaignDetailsInput,
    )


def _make_create_campaign(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        name: str = "",
        objective: str = "",
        status: str = "PAUSED",
        special_ad_categories: Optional[list[str]] = None,
        daily_budget: Optional[int] = None,
        lifetime_budget: Optional[int] = None,
        buying_type: Optional[str] = None,
        bid_strategy: Optional[str] = None,
        use_adset_level_budgets: bool = False,
    ) -> str:
        body: dict[str, Any] = {
            "name": name,
            "objective": objective,
            "status": status,
            "special_ad_categories": special_ad_categories or [],
        }
        if not use_adset_level_budgets:
            if daily_budget is not None:
                body["daily_budget"] = daily_budget
            if lifetime_budget is not None:
                body["lifetime_budget"] = lifetime_budget
        else:
            body["is_adset_budget_sharing_enabled"] = False
        if buying_type:
            body["buying_type"] = buying_type
        if bid_strategy:
            body["bid_strategy"] = bid_strategy
        data = await _meta_post(client, f"{account_id}/campaigns", body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_create_campaign",
        description="Create a new campaign. Objectives: OUTCOME_AWARENESS, OUTCOME_TRAFFIC, OUTCOME_ENGAGEMENT, OUTCOME_LEADS, OUTCOME_SALES, OUTCOME_APP_PROMOTION.",
        args_schema=CreateCampaignInput,
    )


def _make_update_campaign(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        campaign_id: str = "",
        name: Optional[str] = None,
        status: Optional[str] = None,
        daily_budget: Optional[int] = None,
        lifetime_budget: Optional[int] = None,
        bid_strategy: Optional[str] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if status is not None:
            body["status"] = status
        if daily_budget is not None:
            body["daily_budget"] = daily_budget
        if lifetime_budget is not None:
            body["lifetime_budget"] = lifetime_budget
        if bid_strategy is not None:
            body["bid_strategy"] = bid_strategy
        if not body:
            return json.dumps({"error": "No update parameters provided"}, indent=2)
        data = await _meta_post(client, campaign_id, body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_update_campaign",
        description="Update an existing campaign's name, status, budget, or bid strategy.",
        args_schema=UpdateCampaignInput,
    )


# -- Ad Sets --

def _make_get_adsets(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        limit: int = 10,
        campaign_id: Optional[str] = None,
    ) -> str:
        endpoint = f"{campaign_id}/adsets" if campaign_id else f"{account_id}/adsets"
        params = {
            "fields": "id,name,campaign_id,status,daily_budget,lifetime_budget,targeting,bid_amount,bid_strategy,optimization_goal,billing_event,start_time,end_time,created_time,updated_time,is_dynamic_creative",
            "limit": limit,
        }
        data = await client.get(f"{_API}/{endpoint}", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_adsets",
        description="List ad sets for an account or campaign.",
        args_schema=GetAdSetsInput,
    )


def _make_get_adset_details(client: NangoProxyClient) -> StructuredTool:
    async def _run(adset_id: str = "") -> str:
        params = {
            "fields": "id,name,campaign_id,status,daily_budget,lifetime_budget,targeting,bid_amount,bid_strategy,optimization_goal,billing_event,start_time,end_time,created_time,updated_time,destination_type,promoted_object,is_dynamic_creative,budget_remaining",
        }
        data = await client.get(f"{_API}/{adset_id}", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_adset_details",
        description="Get detailed information about a specific ad set.",
        args_schema=GetAdSetDetailsInput,
    )


def _make_create_adset(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        campaign_id: str = "",
        name: str = "",
        optimization_goal: str = "",
        billing_event: str = "",
        status: str = "PAUSED",
        daily_budget: Optional[int] = None,
        lifetime_budget: Optional[int] = None,
        targeting: Optional[dict[str, Any]] = None,
        bid_amount: Optional[int] = None,
        bid_strategy: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        destination_type: Optional[str] = None,
        promoted_object: Optional[dict[str, Any]] = None,
        is_dynamic_creative: Optional[bool] = None,
    ) -> str:
        if not targeting:
            targeting = {
                "age_min": 18,
                "age_max": 65,
                "geo_locations": {"countries": ["US"]},
                "targeting_automation": {"advantage_audience": 1},
            }
        if "targeting_automation" not in targeting:
            targeting["targeting_automation"] = {"advantage_audience": 0}

        body: dict[str, Any] = {
            "name": name,
            "campaign_id": campaign_id,
            "status": status,
            "optimization_goal": optimization_goal,
            "billing_event": billing_event,
            "targeting": targeting,
        }
        if daily_budget is not None:
            body["daily_budget"] = daily_budget
        if lifetime_budget is not None:
            body["lifetime_budget"] = lifetime_budget
        if bid_amount is not None:
            body["bid_amount"] = bid_amount
        if bid_strategy:
            body["bid_strategy"] = bid_strategy
        if start_time:
            body["start_time"] = start_time
        if end_time:
            body["end_time"] = end_time
        if destination_type:
            body["destination_type"] = destination_type
        if promoted_object:
            body["promoted_object"] = promoted_object
        if is_dynamic_creative is not None:
            body["is_dynamic_creative"] = is_dynamic_creative
        data = await _meta_post(client, f"{account_id}/adsets", body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_create_adset",
        description="Create a new ad set with targeting, budget, and bid settings.",
        args_schema=CreateAdSetInput,
    )


def _make_update_adset(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        adset_id: str = "",
        status: Optional[str] = None,
        targeting: Optional[dict[str, Any]] = None,
        daily_budget: Optional[int] = None,
        lifetime_budget: Optional[int] = None,
        bid_amount: Optional[int] = None,
        bid_strategy: Optional[str] = None,
        optimization_goal: Optional[str] = None,
        frequency_control_specs: Optional[list[dict[str, Any]]] = None,
        is_dynamic_creative: Optional[bool] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if status is not None:
            body["status"] = status
        if targeting is not None:
            body["targeting"] = targeting
        if daily_budget is not None:
            body["daily_budget"] = daily_budget
        if lifetime_budget is not None:
            body["lifetime_budget"] = lifetime_budget
        if bid_amount is not None:
            body["bid_amount"] = bid_amount
        if bid_strategy is not None:
            body["bid_strategy"] = bid_strategy
        if optimization_goal is not None:
            body["optimization_goal"] = optimization_goal
        if frequency_control_specs is not None:
            body["frequency_control_specs"] = frequency_control_specs
        if is_dynamic_creative is not None:
            body["is_dynamic_creative"] = is_dynamic_creative
        if not body:
            return json.dumps({"error": "No update parameters provided"}, indent=2)
        data = await _meta_post(client, adset_id, body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_update_adset",
        description="Update an ad set's status, targeting, budget, or bid settings.",
        args_schema=UpdateAdSetInput,
    )


# -- Ads --

def _make_get_ads(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        limit: int = 10,
        campaign_id: Optional[str] = None,
        adset_id: Optional[str] = None,
    ) -> str:
        if adset_id:
            endpoint = f"{adset_id}/ads"
        elif campaign_id:
            endpoint = f"{campaign_id}/ads"
        else:
            endpoint = f"{account_id}/ads"
        params = {
            "fields": "id,name,adset_id,campaign_id,status,creative,created_time,updated_time,bid_amount,tracking_specs",
            "limit": limit,
        }
        data = await client.get(f"{_API}/{endpoint}", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_ads",
        description="List ads for an account, campaign, or ad set.",
        args_schema=GetAdsInput,
    )


def _make_get_ad_details(client: NangoProxyClient) -> StructuredTool:
    async def _run(ad_id: str = "") -> str:
        params = {
            "fields": "id,name,adset_id,campaign_id,status,creative,created_time,updated_time,bid_amount,tracking_specs,preview_shareable_link",
        }
        data = await client.get(f"{_API}/{ad_id}", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_ad_details",
        description="Get detailed information about a specific ad.",
        args_schema=GetAdDetailsInput,
    )


def _make_create_ad(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        name: str = "",
        adset_id: str = "",
        creative_id: str = "",
        status: str = "PAUSED",
        bid_amount: Optional[int] = None,
        tracking_specs: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        body: dict[str, Any] = {
            "name": name,
            "adset_id": adset_id,
            "creative": {"creative_id": creative_id},
            "status": status,
        }
        if bid_amount is not None:
            body["bid_amount"] = bid_amount
        if tracking_specs is not None:
            body["tracking_specs"] = tracking_specs
        data = await _meta_post(client, f"{account_id}/ads", body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_create_ad",
        description="Create a new ad linking an ad set to a creative.",
        args_schema=CreateAdInput,
    )


def _make_update_ad(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        ad_id: str = "",
        status: Optional[str] = None,
        bid_amount: Optional[int] = None,
        creative_id: Optional[str] = None,
        tracking_specs: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        body: dict[str, Any] = {}
        if status:
            body["status"] = status
        if bid_amount is not None:
            body["bid_amount"] = bid_amount
        if creative_id is not None:
            body["creative"] = {"creative_id": creative_id}
        if tracking_specs is not None:
            body["tracking_specs"] = tracking_specs
        if not body:
            return json.dumps({"error": "No update parameters provided"}, indent=2)
        data = await _meta_post(client, ad_id, body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_update_ad",
        description="Update an ad's status, bid, creative, or tracking specs.",
        args_schema=UpdateAdInput,
    )


# -- Creatives --

def _make_get_creative_details(client: NangoProxyClient) -> StructuredTool:
    async def _run(creative_id: str = "") -> str:
        params = {
            "fields": "id,name,status,thumbnail_url,image_url,image_hash,object_story_spec,asset_feed_spec,url_tags,link_url",
        }
        data = await client.get(f"{_API}/{creative_id}", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_creative_details",
        description="Get detailed information about a specific ad creative.",
        args_schema=GetCreativeDetailsInput,
    )


def _make_get_ad_creatives(client: NangoProxyClient) -> StructuredTool:
    async def _run(ad_id: str = "") -> str:
        params = {
            "fields": "id,name,status,thumbnail_url,image_url,image_hash,object_story_spec,asset_feed_spec",
        }
        data = await client.get(f"{_API}/{ad_id}/adcreatives", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_ad_creatives",
        description="Get creative details for a specific ad.",
        args_schema=GetAdCreativesInput,
    )


def _make_create_ad_creative(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        name: Optional[str] = None,
        page_id: Optional[str] = None,
        link_url: Optional[str] = None,
        image_hash: Optional[str] = None,
        image_hashes: Optional[list[str]] = None,
        video_id: Optional[str] = None,
        thumbnail_url: Optional[str] = None,
        message: Optional[str] = None,
        headline: Optional[str] = None,
        description: Optional[str] = None,
        call_to_action_type: Optional[str] = None,
        optimization_type: Optional[str] = None,
        instagram_actor_id: Optional[str] = None,
        lead_gen_form_id: Optional[str] = None,
    ) -> str:
        account_id = _ensure_act_prefix(account_id)
        media_count = sum(1 for x in [image_hash, image_hashes, video_id] if x)
        if media_count != 1:
            return json.dumps({"error": "Provide exactly one of image_hash, image_hashes, or video_id"}, indent=2)
        if not link_url and not lead_gen_form_id:
            return json.dumps({"error": "link_url is required (unless using lead_gen_form_id)"}, indent=2)

        import time as _time
        creative_name = name or f"Creative {int(_time.time())}"
        use_asset_feed = bool(image_hashes or optimization_type)

        body: dict[str, Any] = {"name": creative_name}

        if use_asset_feed:
            asset_feed: dict[str, Any] = {"link_urls": [{"website_url": link_url}]}
            if image_hashes:
                asset_feed["images"] = [{"hash": h} for h in image_hashes]
                asset_feed["ad_formats"] = ["AUTOMATIC_FORMAT"] if optimization_type == "DEGREES_OF_FREEDOM" else ["SINGLE_IMAGE"]
            elif image_hash:
                asset_feed["images"] = [{"hash": image_hash}]
                asset_feed["ad_formats"] = ["SINGLE_IMAGE"]
            elif video_id:
                asset_feed["videos"] = [{"video_id": video_id}]
                asset_feed["ad_formats"] = ["SINGLE_VIDEO"]
            if optimization_type:
                asset_feed["optimization_type"] = optimization_type
            if headline:
                asset_feed["titles"] = [{"text": headline}]
            if description:
                asset_feed["descriptions"] = [{"text": description}]
            if message:
                asset_feed["bodies"] = [{"text": message}]
            if call_to_action_type:
                asset_feed["call_to_action_types"] = [call_to_action_type]
            body["asset_feed_spec"] = asset_feed
            if video_id:
                video_anchor: dict[str, Any] = {"video_id": video_id}
                if thumbnail_url:
                    video_anchor["image_url"] = thumbnail_url
                body["object_story_spec"] = {"page_id": page_id, "video_data": video_anchor}
            else:
                body["object_story_spec"] = {"page_id": page_id, "link_data": {"link": link_url}}
        else:
            if video_id:
                video_data: dict[str, Any] = {"video_id": video_id}
                if thumbnail_url:
                    video_data["image_url"] = thumbnail_url
                if message:
                    video_data["message"] = message
                if headline:
                    video_data["title"] = headline
                cta_value: dict[str, Any] = {}
                if link_url:
                    cta_value["link"] = link_url
                if lead_gen_form_id:
                    cta_value["lead_gen_form_id"] = lead_gen_form_id
                cta_type = call_to_action_type or ("LEARN_MORE" if link_url else None)
                if cta_type:
                    cta: dict[str, Any] = {"type": cta_type}
                    if cta_value:
                        cta["value"] = cta_value
                    video_data["call_to_action"] = cta
                body["object_story_spec"] = {"page_id": page_id, "video_data": video_data}
            else:
                link_data: dict[str, Any] = {"image_hash": image_hash, "link": link_url}
                if message:
                    link_data["message"] = message
                if headline:
                    link_data["name"] = headline
                if description:
                    link_data["description"] = description
                if call_to_action_type:
                    cta_obj: dict[str, Any] = {"type": call_to_action_type}
                    if lead_gen_form_id:
                        cta_obj["value"] = {"lead_gen_form_id": lead_gen_form_id}
                    link_data["call_to_action"] = cta_obj
                body["object_story_spec"] = {"page_id": page_id, "link_data": link_data}

        if instagram_actor_id and "object_story_spec" in body:
            body["object_story_spec"]["instagram_user_id"] = instagram_actor_id

        data = await _meta_post(client, f"{account_id}/adcreatives", body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_create_ad_creative",
        description="Create a new ad creative with image, video, text, and CTA settings.",
        args_schema=CreateAdCreativeInput,
    )


def _make_update_ad_creative(client: NangoProxyClient) -> StructuredTool:
    async def _run(creative_id: str = "", name: Optional[str] = None) -> str:
        if not name:
            return json.dumps({"error": "Only the 'name' field can be updated on existing creatives"}, indent=2)
        data = await _meta_post(client, creative_id, {"name": name})
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_update_ad_creative",
        description="Update an ad creative's name. Content changes require creating a new creative.",
        args_schema=UpdateAdCreativeInput,
    )


def _make_upload_ad_image(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: str = "",
        image_url: Optional[str] = None,
        file: Optional[str] = None,
        name: Optional[str] = None,
    ) -> str:
        account_id = _ensure_act_prefix(account_id)
        if not file and not image_url:
            return json.dumps({"error": "Provide either 'file' (base64/data-URL) or 'image_url'"}, indent=2)

        encoded_image = ""
        inferred_name = name or ""

        if file:
            if file.startswith("data:") and "base64," in file:
                _, payload = file.split("base64,", 1)
                encoded_image = payload.strip()
            else:
                encoded_image = file.strip()
            if not inferred_name:
                inferred_name = "upload.png"
        else:
            import httpx
            async with httpx.AsyncClient(timeout=30.0) as http:
                resp = await http.get(image_url)
                resp.raise_for_status()
                encoded_image = base64.b64encode(resp.content).decode()
            if not inferred_name:
                import os
                inferred_name = os.path.basename(image_url.split("?")[0]) or "upload.jpg"

        final_name = name or inferred_name or "upload.png"
        body = {"bytes": encoded_image, "name": final_name}
        data = await _meta_post(client, f"{account_id}/adimages", body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_upload_ad_image",
        description="Upload an image to the ad account for use in creatives. Returns the image hash.",
        args_schema=UploadAdImageInput,
    )


def _make_get_ad_image(client: NangoProxyClient) -> StructuredTool:
    async def _run(ad_id: str = "") -> str:
        ad_data = await client.get(f"{_API}/{ad_id}", params={"fields": "creative{{id}},account_id"})
        if "error" in ad_data:
            return json.dumps(ad_data, indent=2)
        creative_id = ad_data.get("creative", {}).get("id")
        if not creative_id:
            return json.dumps({"error": "No creative found for this ad"}, indent=2)

        creative_data = await client.get(f"{_API}/{creative_id}", params={"fields": "id,name,image_hash,thumbnail_url,image_url,object_story_spec"})
        image_url = creative_data.get("image_url") or creative_data.get("thumbnail_url")
        oss = creative_data.get("object_story_spec", {})
        if not image_url:
            link_data = oss.get("link_data", {})
            image_url = link_data.get("picture") or link_data.get("image_url")
        return json.dumps({
            "ad_id": ad_id,
            "creative_id": creative_id,
            "image_hash": creative_data.get("image_hash"),
            "image_url": image_url,
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_ad_image",
        description="Get the image URL and hash for an ad's creative.",
        args_schema=GetAdImageInput,
    )


# -- Pages --

def _make_get_account_pages(client: NangoProxyClient) -> StructuredTool:
    async def _run(account_id: str = "") -> str:
        if account_id == "me":
            data = await client.get(f"{_API}/me/accounts", params={"fields": "id,name,username,category,fan_count,link"})
            return json.dumps(data, indent=2)

        account_id = _ensure_act_prefix(account_id)
        pages: list[dict] = []
        for endpoint in [f"{account_id}/client_pages", f"{account_id}/assigned_pages"]:
            try:
                data = await client.get(f"{_API}/{endpoint}", params={"fields": "id,name,username,category"})
                for p in data.get("data", []):
                    if p.get("id") and p["id"] not in {x["id"] for x in pages}:
                        pages.append(p)
            except Exception:
                continue
        return json.dumps({"data": pages, "total": len(pages)}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_account_pages",
        description="Get Facebook Pages associated with an ad account.",
        args_schema=GetAccountPagesInput,
    )


def _make_search_pages_by_name(client: NangoProxyClient) -> StructuredTool:
    async def _run(account_id: str = "", search_term: Optional[str] = None) -> str:
        account_id = _ensure_act_prefix(account_id)
        pages: list[dict] = []
        for endpoint in [f"{account_id}/client_pages", f"{account_id}/assigned_pages"]:
            try:
                data = await client.get(f"{_API}/{endpoint}", params={"fields": "id,name,username,category"})
                for p in data.get("data", []):
                    if p.get("id") and p["id"] not in {x["id"] for x in pages}:
                        pages.append(p)
            except Exception:
                continue
        if search_term:
            term = search_term.lower()
            pages = [p for p in pages if term in p.get("name", "").lower()]
        return json.dumps({"data": pages, "total": len(pages), "search_term": search_term}, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_search_pages_by_name",
        description="Search for pages by name within an ad account.",
        args_schema=SearchPagesByNameInput,
    )


# -- Insights --

_REDUNDANT_ACTION_PREFIXES = (
    "omni_", "onsite_web_app_", "onsite_web_", "onsite_app_",
    "web_app_in_store_", "offsite_conversion.fb_pixel_",
)


def _strip_redundant_actions(row: dict) -> dict:
    for key in ("actions", "action_values", "cost_per_action_type"):
        items = row.get(key)
        if not isinstance(items, list):
            continue
        row[key] = [
            item for item in items
            if not any(item.get("action_type", "").startswith(p) for p in _REDUNDANT_ACTION_PREFIXES)
        ]
    return row


def _make_get_insights(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        object_id: str = "",
        time_range: Optional[str] = "maximum",
        breakdown: Optional[str] = None,
        level: str = "ad",
        limit: int = 25,
        after: Optional[str] = None,
        compact: bool = False,
    ) -> str:
        params: dict[str, Any] = {
            "fields": "account_id,account_name,campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name,impressions,clicks,spend,cpc,cpm,ctr,reach,frequency,actions,action_values,conversions,unique_clicks,cost_per_action_type",
            "level": level,
            "limit": limit,
        }
        if time_range:
            try:
                parsed = json.loads(time_range)
                if isinstance(parsed, dict) and "since" in parsed:
                    params["time_range"] = time_range
                else:
                    params["date_preset"] = time_range
            except (json.JSONDecodeError, TypeError):
                params["date_preset"] = time_range
        if breakdown:
            params["breakdowns"] = breakdown
        if after:
            params["after"] = after
        data = await client.get(f"{_API}/{object_id}/insights", params=params)
        if compact and isinstance(data, dict):
            for row in data.get("data", []):
                if isinstance(row, dict):
                    _strip_redundant_actions(row)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_insights",
        description="Get performance insights (impressions, clicks, spend, conversions) for campaigns, ad sets, or ads.",
        args_schema=GetInsightsInput,
    )


# -- Targeting --

def _make_search_interests(client: NangoProxyClient) -> StructuredTool:
    async def _run(query: str = "", limit: int = 25) -> str:
        params = {"type": "adinterest", "q": query, "limit": limit}
        data = await client.get(f"{_API}/search", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_search_interests",
        description="Search for interest targeting options by keyword.",
        args_schema=SearchInterestsInput,
    )


def _make_get_interest_suggestions(client: NangoProxyClient) -> StructuredTool:
    async def _run(interest_list: list[str] | None = None, limit: int = 25) -> str:
        params: dict[str, Any] = {
            "type": "adinterestsuggestion",
            "interest_list": json.dumps(interest_list or []),
            "limit": limit,
        }
        data = await client.get(f"{_API}/search", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_get_interest_suggestions",
        description="Get interest suggestions based on existing interests.",
        args_schema=GetInterestSuggestionsInput,
    )


def _make_estimate_audience_size(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        account_id: Optional[str] = None,
        targeting: Optional[dict[str, Any]] = None,
        optimization_goal: str = "REACH",
        interest_list: Optional[list[str]] = None,
        interest_fbid_list: Optional[list[str]] = None,
    ) -> str:
        if (interest_list or interest_fbid_list) and not targeting:
            params: dict[str, Any] = {"type": "adinterestvalid"}
            if interest_list:
                params["interest_list"] = json.dumps(interest_list)
            if interest_fbid_list:
                params["interest_fbid_list"] = json.dumps(interest_fbid_list)
            data = await client.get(f"{_API}/search", params=params)
            return json.dumps(data, indent=2)

        if not account_id or not targeting:
            return json.dumps({"error": "account_id and targeting are required for audience estimation"}, indent=2)

        params_re: dict[str, Any] = {"targeting_spec": json.dumps(targeting)}
        data = await client.get(f"{_API}/{account_id}/reachestimate", params=params_re)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_estimate_audience_size",
        description="Estimate audience size for targeting specs or validate interest IDs.",
        args_schema=EstimateAudienceSizeInput,
    )


def _make_search_behaviors(client: NangoProxyClient) -> StructuredTool:
    async def _run(limit: int = 50) -> str:
        params = {"type": "adTargetingCategory", "class": "behaviors", "limit": limit}
        data = await client.get(f"{_API}/search", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_search_behaviors",
        description="Get all available behavior targeting options.",
        args_schema=SearchBehaviorsInput,
    )


def _make_search_demographics(client: NangoProxyClient) -> StructuredTool:
    async def _run(demographic_class: str = "demographics", limit: int = 50) -> str:
        params = {"type": "adTargetingCategory", "class": demographic_class, "limit": limit}
        data = await client.get(f"{_API}/search", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_search_demographics",
        description="Get demographic targeting options (demographics, life_events, industries, income, etc.).",
        args_schema=SearchDemographicsInput,
    )


def _make_search_geo_locations(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        query: str = "",
        location_types: Optional[list[str]] = None,
        limit: int = 25,
    ) -> str:
        params: dict[str, Any] = {"type": "adgeolocation", "q": query, "limit": limit}
        if location_types:
            params["location_types"] = json.dumps(location_types)
        data = await client.get(f"{_API}/search", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_search_geo_locations",
        description="Search for geographic targeting locations (cities, countries, regions, zips).",
        args_schema=SearchGeoLocationsInput,
    )


# -- Budget Schedules --

def _make_create_budget_schedule(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        campaign_id: str = "",
        budget_value: int = 0,
        budget_value_type: str = "",
        time_start: int = 0,
        time_end: int = 0,
    ) -> str:
        body = {
            "budget_value": budget_value,
            "budget_value_type": budget_value_type,
            "time_start": time_start,
            "time_end": time_end,
        }
        data = await _meta_post(client, f"{campaign_id}/budget_schedules", body)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_create_budget_schedule",
        description="Create a budget schedule for time-based budget adjustments on a campaign.",
        args_schema=CreateBudgetScheduleInput,
    )


# -- Ads Library --

def _make_search_ads_archive(client: NangoProxyClient) -> StructuredTool:
    async def _run(
        search_terms: str = "",
        ad_reached_countries: list[str] | None = None,
        ad_type: str = "ALL",
        limit: int = 25,
    ) -> str:
        params: dict[str, Any] = {
            "search_terms": search_terms,
            "ad_type": ad_type,
            "ad_reached_countries": json.dumps(ad_reached_countries or []),
            "limit": limit,
            "fields": "ad_creation_time,ad_creative_body,ad_creative_link_caption,ad_creative_link_description,ad_creative_link_title,ad_delivery_start_time,ad_delivery_stop_time,ad_snapshot_url,currency,page_id,page_name,publisher_platform,spend",
        }
        data = await client.get(f"{_API}/ads_archive", params=params)
        return json.dumps(data, indent=2)

    return StructuredTool.from_function(
        coroutine=_run,
        name="nango_facebook_search_ads_archive",
        description="Search the Facebook Ads Library archive for ads matching a query.",
        args_schema=SearchAdsArchiveInput,
    )


# ---------------------------------------------------------------------------
# Public builder
# ---------------------------------------------------------------------------

def build_nango_facebook_tools(connection_id: str) -> list[StructuredTool]:
    """Create all Nango-backed Facebook/Meta Ads tools.

    *connection_id* identifies the user's Nango connection and is looked up
    from the ``user_nango_connections`` table at load time.
    """
    client = NangoProxyClient(PROVIDER_CONFIG_KEY, connection_id=connection_id)
    return [
        # Accounts
        _make_get_ad_accounts(client),
        _make_get_account_info(client),
        # Campaigns
        _make_get_campaigns(client),
        _make_get_campaign_details(client),
        _make_create_campaign(client),
        _make_update_campaign(client),
        # Ad Sets
        _make_get_adsets(client),
        _make_get_adset_details(client),
        _make_create_adset(client),
        _make_update_adset(client),
        # Ads
        _make_get_ads(client),
        _make_get_ad_details(client),
        _make_create_ad(client),
        _make_update_ad(client),
        # Creatives
        _make_get_creative_details(client),
        _make_get_ad_creatives(client),
        _make_create_ad_creative(client),
        _make_update_ad_creative(client),
        _make_upload_ad_image(client),
        _make_get_ad_image(client),
        # Pages
        _make_get_account_pages(client),
        _make_search_pages_by_name(client),
        # Insights
        _make_get_insights(client),
        # Targeting
        _make_search_interests(client),
        _make_get_interest_suggestions(client),
        _make_estimate_audience_size(client),
        _make_search_behaviors(client),
        _make_search_demographics(client),
        _make_search_geo_locations(client),
        # Budget
        _make_create_budget_schedule(client),
        # Ads Library
        _make_search_ads_archive(client),
    ]
