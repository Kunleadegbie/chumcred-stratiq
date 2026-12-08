# components/navigation.py

ROLE_PAGES = {

    "Admin": [
        ("🏠 Home", "pages/1_Home.py"),
        ("➕ New Review", "pages/2_New_Review.py"),
        ("📊 Financial Analyzer", "pages/11_Financial_Analyzer.py"),
        ("📝 Data Input", "pages/3_Data_Input.py"),
        ("📈 Scoring", "pages/4_Scoring_Dashboard.py"),
        ("📊 Benchmarking", "pages/5_Benchmarking.py"),
        ("🧭 SWOT", "pages/6_SWOT.py"),
        ("💡 Recommendations", "pages/7_Recommendations.py"),
        ("🧠 Advisor", "pages/9_Advisor.py"),
        ("💳 Subscription", "pages/10_Subscription.py"),
        ("⚙️ Admin Config", "pages/8_Admin_Config.py"),
    ],

    "CEO": [
        ("🏠 Home", "pages/1_Home.py"),
        ("📈 Scoring", "pages/4_Scoring_Dashboard.py"),
        ("📊 Benchmarking", "pages/5_Benchmarking.py"),
        ("🧭 SWOT", "pages/6_SWOT.py"),
        ("💡 Recommendations", "pages/7_Recommendations.py"),
        ("🧠 Advisor", "pages/9_Advisor.py"),
        ("💳 Subscription", "pages/10_Subscription.py"),
        ("📊 Financial Analyzer", "pages/11_Financial_Analyzer.py"),
    ],

    "Analyst": [
        ("🏠 Home", "pages/1_Home.py"),
        ("➕ New Review", "pages/2_New_Review.py"),
        ("📊 Financial Analyzer", "pages/11_Financial_Analyzer.py"),
        ("📝 Data Input", "pages/3_Data_Input.py"),
        ("📈 Scoring", "pages/4_Scoring_Dashboard.py"),
        ("📊 Benchmarking", "pages/5_Benchmarking.py"),
        ("🧭 SWOT", "pages/6_SWOT.py"),
        ("💡 Recommendations", "pages/7_Recommendations.py"),
        ("💳 Subscription", "pages/10_Subscription.py"),
    ],
}

# Both customer roles have the same product navigation; admin functions stay private.
for _role in ("CEO", "Analyst"):
    ROLE_PAGES[_role] = [(label, path) for label, path in ROLE_PAGES["Admin"] if path != "pages/8_Admin_Config.py"]
