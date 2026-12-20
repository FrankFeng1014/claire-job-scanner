"""2026-12-20：风险/合规/治理岗不再被“技术岗”规则误删；“2 Locations” 按链接里的城市判断。"""
import pytest

from scanner import filters


def st(title, loc="Toronto, ON", url=""):
    return filters.classify({"title": title, "location": loc, "url": url})[0]


@pytest.mark.parametrize("title", [
    "T&T - Cyber Strategy & Transformation - New Grad 2027",
    "T&T - Cyber - Digital Trust & Privacy - New Grad Fall 2027 - Multiple Locations",
    "Analyst/Consultant - Financial Engineering & Modeling- New Grad 2027 - Toronto",
    "Associate - EY-Parthenon, Software Strategy (2027 Graduates)",
    "New Grad: Junior IT/IS Auditor, Technology Risk Assurance (Toronto or Calgary)",
    "Policy Advisor", "Regulatory Analyst", "Market Conduct Examiner", "Internal Controls Analyst",
])
def test_risk_and_policy_roles_kept(title):
    assert st(title) != "irrelevant"


@pytest.mark.parametrize("title", [
    "Analyst, IT Governance, Risk, and Compliance", "Cyber Risk Management Analyst",
    "Vendor Cyber Risk Assessment Analyst",
])
def test_experienced_tech_risk_roles_need_review(title):
    assert st(title) == "review"


@pytest.mark.parametrize("title", [
    "Cyber Security Engineer", "SOC Analyst", "Infrastructure Engineer", "Data Scientist, Model Validation",
    "Software Engineer, New Grad", "Cloud Risk Architect", "T&T - Cyber - Enterprise Security - New Grad Fall 2027",
    "Senior Manager, AI Governance", "Director, Technology Risk", "Lead, AI Governance", "IT Support Analyst",
    "Cyber Risk Developer",
])
def test_real_tech_and_senior_still_excluded(title):
    assert st(title) == "irrelevant"


WD = "https://x.wd3.myworkdayjobs.com/en-US/S/job/{}/Analyst_1"


@pytest.mark.parametrize("seg,title,expect", [
    ("Toronto---Bay-St", "New Grad: Junior Accountant, Assurance", "relevant"),
    ("Ottawa-ON", "Financial Analyst", "relevant"),
    ("Calgary", "New Grad: Junior Auditor (Toronto or Calgary)", "review"),
    ("Halifax-NS", "Financial Analyst", "irrelevant"),
    ("Burlington-MA", "Financial Analyst", "irrelevant"),
    ("Pune-India", "Financial Analyst", "irrelevant"),
])
def test_multi_location_uses_city_in_url(seg, title, expect):
    assert st(title, "2 Locations", WD.format(seg)) == expect


def test_resume_version_for_new_roles():
    assert filters.resume_version("T&T - Cyber Strategy & Transformation - New Grad 2027") == "Audit_FinOps"
    assert filters.resume_version("Regulatory Analyst") == "Audit_FinOps"
    assert filters.resume_version("Data Governance Analyst") == "Business_Analyst"
    assert filters.resume_version("Credit Risk Analyst") == "Finance"
