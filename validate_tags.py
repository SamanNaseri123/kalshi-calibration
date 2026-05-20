"""
Tag Validation Script

This script validates the CUSTOM_TAGS list in tag_config.py to ensure:
1. No duplicate tags
2. All tags are lowercase
3. No leading/trailing whitespace
4. No empty strings

Helps maintain clean tag configuration.
"""

from tag_config import CUSTOM_TAGS
from collections import Counter

def validate_tags():
    """
    Validate the CUSTOM_TAGS list and report any issues.

    Returns:
        bool: True if validation passes, False otherwise
    """
    print("=" * 80)
    print("TAG VALIDATION SCRIPT")
    print("=" * 80)
    print()

    issues_found = False

    # Check total count
    print(f"Total tags: {len(CUSTOM_TAGS)}")
    print()

    # 1. Check for duplicates
    print("1. Checking for duplicate tags...")
    tag_counts = Counter(CUSTOM_TAGS)
    duplicates = {tag: count for tag, count in tag_counts.items() if count > 1}

    if duplicates:
        issues_found = True
        print("   [X] DUPLICATES FOUND:")
        for tag, count in duplicates.items():
            print(f"      - '{tag}' appears {count} times")
    else:
        print("   [OK] No duplicates found")
    print()

    # 2. Check for case sensitivity issues
    print("2. Checking for case sensitivity issues...")
    lowercase_tags = [tag.lower() for tag in CUSTOM_TAGS]
    lowercase_counts = Counter(lowercase_tags)
    case_issues = {tag: count for tag, count in lowercase_counts.items() if count > 1}

    if case_issues:
        issues_found = True
        print("   [X] CASE SENSITIVITY ISSUES (same tag with different cases):")
        for tag_lower, count in case_issues.items():
            # Find all variations
            variations = [tag for tag in CUSTOM_TAGS if tag.lower() == tag_lower]
            print(f"      - Variations of '{tag_lower}': {variations}")
    else:
        print("   [OK] No case sensitivity issues")
    print()

    # 3. Check that all tags are lowercase
    print("3. Checking that all tags are lowercase...")
    non_lowercase = [tag for tag in CUSTOM_TAGS if tag != tag.lower()]

    if non_lowercase:
        issues_found = True
        print("   [X] NON-LOWERCASE TAGS FOUND:")
        for tag in non_lowercase:
            print(f"      - '{tag}' should be '{tag.lower()}'")
    else:
        print("   [OK] All tags are lowercase")
    print()

    # 4. Check for whitespace issues
    print("4. Checking for whitespace issues...")
    whitespace_issues = [tag for tag in CUSTOM_TAGS if tag != tag.strip()]

    if whitespace_issues:
        issues_found = True
        print("   [X] WHITESPACE ISSUES FOUND:")
        for tag in whitespace_issues:
            print(f"      - '{tag}' has leading/trailing whitespace")
    else:
        print("   [OK] No whitespace issues")
    print()

    # 5. Check for empty strings
    print("5. Checking for empty strings...")
    empty_tags = [i for i, tag in enumerate(CUSTOM_TAGS) if not tag or not tag.strip()]

    if empty_tags:
        issues_found = True
        print("   [X] EMPTY TAGS FOUND:")
        for idx in empty_tags:
            print(f"      - Empty tag at index {idx}")
    else:
        print("   [OK] No empty tags")
    print()

    # 6. Display tag statistics
    print("6. Tag Statistics:")
    print(f"   - Unique tags: {len(set(CUSTOM_TAGS))}")
    print(f"   - Longest tag: '{max(CUSTOM_TAGS, key=len)}' ({len(max(CUSTOM_TAGS, key=len))} chars)")
    print(f"   - Shortest tag: '{min(CUSTOM_TAGS, key=len)}' ({len(min(CUSTOM_TAGS, key=len))} chars)")

    # Count multi-word tags
    multi_word = [tag for tag in CUSTOM_TAGS if ' ' in tag]
    print(f"   - Multi-word tags: {len(multi_word)}")
    if multi_word:
        print(f"     Examples: {', '.join(multi_word[:5])}")
    print()

    # 7. Display all tags alphabetically
    print("7. All tags (alphabetically sorted):")
    sorted_tags = sorted(set(CUSTOM_TAGS))
    for i, tag in enumerate(sorted_tags, 1):
        print(f"   {i:2}. {tag}")
    print()

    # Final summary
    print("=" * 80)
    print("VALIDATION SUMMARY")
    print("=" * 80)

    if issues_found:
        print("[X] VALIDATION FAILED - Issues found above")
        print("\nRecommended fixes:")
        print("1. Edit tag_config.py to fix the issues")
        print("2. Run this script again to verify fixes")
        print("3. Run update_existing_csvs.py to reprocess CSVs if tags changed")
        return False
    else:
        print("[OK] VALIDATION PASSED - All checks passed!")
        print("\nYour tag configuration is clean and ready to use.")
        return True

def generate_tag_report():
    """Generate a detailed tag report for documentation."""
    print("\n" + "=" * 80)
    print("TAG REPORT FOR DOCUMENTATION")
    print("=" * 80)
    print("\nCopy this to your README or documentation:\n")
    print("### Current Tags")
    print(f"\n**Total**: {len(set(CUSTOM_TAGS))} unique tags\n")

    # Group tags by category (heuristic)
    categories = {
        'Politics': ['election', 'president', 'congress', 'senate', 'vote', 'government', 'biden', 'trump'],
        'Crypto': ['bitcoin', 'ethereum', 'cryptocurrency', 'blockchain', 'btc', 'eth', 'token'],
        'Sports': ['nfl', 'nba', 'superbowl', 'championship', 'game', 'team', 'player', 'win'],
        'Economy': ['federal reserve', 'interest rate', 'fomc', 'powell', 'monetary policy'],
        'Tech': ['apple', 'google', 'microsoft', 'ai', 'software', 'startup', 'ipo'],
        'Entertainment': ['emmys', 'grammys', 'music']
    }

    # Find tags in each category
    for category, expected_tags in categories.items():
        found_tags = [tag for tag in expected_tags if tag in CUSTOM_TAGS]
        if found_tags:
            print(f"**{category}**: {', '.join(found_tags)}\n")

    # Find uncategorized tags
    all_categorized = [tag for tags in categories.values() for tag in tags]
    uncategorized = [tag for tag in set(CUSTOM_TAGS) if tag not in all_categorized]
    if uncategorized:
        print(f"**Other**: {', '.join(sorted(uncategorized))}\n")

if __name__ == "__main__":
    import sys

    # Run validation
    validation_passed = validate_tags()

    # Generate report if requested
    if '--report' in sys.argv or '-r' in sys.argv:
        generate_tag_report()

    # Exit with appropriate code
    sys.exit(0 if validation_passed else 1)
