using System.Globalization;
using System.Text.RegularExpressions;
using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #7984: IgnoringCase() and WithOptions(...) apply on Matches(...) and DoesNotMatch(...). They had no effect,
// so DoesNotMatch(regex).IgnoringCase() passed on a text that matches. For a given Regex they are added to its own
// options; a Regex that ignores case under its own culture cannot be rebuilt without changing what it matches, so adding
// an option to it throws at once. Runtime.
internal sealed class Pr7984_MatchesModifiersTests
{
    private static readonly string Text = "abc";
    private static readonly string Lines = "a\nb\nc";

    [Test]
    public async Task A_Modifier_Applies_To_A_Pattern()
    {
        await Assert.That(Text).Matches("B").IgnoringCase();
        await Assert.That(Text).Matches("B").WithOptions(RegexOptions.IgnoreCase);
        await Assert.That(async () => await Assert.That(Text).Matches("B")).Throws<AssertionException>();
    }

    [Test]
    public async Task A_Modifier_Is_Added_To_The_Options_Of_A_Regex()
    {
        // Matches only with both its own Multiline and the added IgnoreCase.
        var regex = new Regex("^B$", RegexOptions.Multiline);

        await Assert.That(Lines).Matches(regex).IgnoringCase();
        await Assert.That(Lines).Matches(regex).WithOptions(RegexOptions.IgnoreCase);
        await Assert.That(async () => await Assert.That(Lines).DoesNotMatch(regex).IgnoringCase()).Throws<AssertionException>();
        await Assert.That(async () => await Assert.That(Lines).DoesNotMatch(regex).WithOptions(RegexOptions.IgnoreCase)).Throws<AssertionException>();
    }

    [Test]
    [Arguments("^i$", RegexOptions.IgnoreCase)]
    [Arguments("(?i:^i$)", RegexOptions.None)]
    public async Task Adding_An_Option_To_A_Regex_That_Ignores_Case_Under_Its_Own_Culture_Throws_At_Once(string pattern, RegexOptions options)
    {
        var regex = UnderTurkishCulture(pattern, options);

#pragma warning disable TUnitAssertions0002 // The modifier throws before there is an assertion to await.
        var exception = Assert.Throws<InvalidOperationException>(() => Assert.That(Text).DoesNotMatch(regex).WithOptions(RegexOptions.Multiline));
#pragma warning restore TUnitAssertions0002

        await Assert.That(exception.Message).Contains("Cannot add RegexOptions.Multiline");
    }

    private static Regex UnderTurkishCulture(string pattern, RegexOptions options)
    {
        var original = CultureInfo.CurrentCulture;
        try
        {
            CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo("tr-TR");
            return new Regex(pattern, options);
        }
        finally
        {
            CultureInfo.CurrentCulture = original;
        }
    }
}
