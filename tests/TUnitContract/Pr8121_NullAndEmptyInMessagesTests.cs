using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #8121: a failure message says null for a null value, and puts quotes around an empty or whitespace-only
// string. A null value was printed as nothing ("but received "), and a null string as an empty one, so a null compared
// with "" read as two equal values. Every other value is printed as before. Runtime.
internal sealed class Pr8121_NullAndEmptyInMessagesTests
{
    private static readonly string? NoText = null;
    private static readonly string Empty = "";
    private static readonly int? NoNumber = null;

    [Test]
    public async Task A_Null_Value_Is_Shown_As_Null()
    {
        await FailsWith(async () => await Assert.That(NoNumber).IsEqualTo(5), "to be equal to 5", "received null");
        await FailsWith(async () => await Assert.That(NoNumber).IsNotEqualTo(NoNumber), "to not be equal to null", "received null");
    }

    [Test]
    public async Task A_Null_String_Differs_From_An_Empty_One()
    {
        await FailsWith(async () => await Assert.That(NoText).IsEqualTo(Empty), "to be equal to \"\"", "received null");
        await FailsWith(async () => await Assert.That(Empty).IsEqualTo(NoText), "to be equal to null", "received \"\"");
        await FailsWith(async () => await Assert.That(Empty).IsNotEqualTo(Empty), "to not be equal to \"\"", "received \"\"");
    }

    [Test]
    public async Task The_Items_Of_A_Collection_Show_It_Too()
    {
        string?[] items = ["a", null, ""];

        await FailsWith(async () => await Assert.That(new[] { "a" }).IsEquivalentTo(items), "to be equivalent to [a, null, \"\"]", "collection has 1 items but expected 3");
        await FailsWith(async () => await Assert.That(items).IsEmpty(), "to be empty", "collection contains items: [a, null, \"\"]");
    }

    [Test]
    public async Task Another_Value_Is_Shown_As_Before()
    {
        int? number = 4;

        await FailsWith(async () => await Assert.That(number).IsEqualTo(5), "to be equal to 5", "received 4");
    }

    private static async Task FailsWith(Func<Task> assertion, string expectation, string actual)
    {
        var failure = await Assert.That(assertion).Throws<AssertionException>();
        var lines = failure!.Message.Split('\n').Select(line => line.TrimEnd('\r')).ToArray();

        await Assert.That(lines[0]).IsEqualTo($"Expected {expectation}");
        await Assert.That(lines[1]).IsEqualTo($"but {actual}");
    }
}
