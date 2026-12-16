using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #8076: .Or and .And keep their meaning before WhenParsedInto<T>() and HasProperty(...). Both ran the previous
// assertion as a plain prerequisite, so .Or behaved like .And. HasProperty(...) reports its own failure once. Runtime.
internal sealed class Pr8076_AndOrIntoParseAndPropertyTests
{
    private static readonly string Number = "123";

    [Test]
    public async Task Or_Passes_When_Only_The_Parsed_Value_Passes()
    {
        await Assert.That(Number).IsEmpty().Or.WhenParsedInto<int>().IsEqualTo(123);
        int parsed = await Assert.That(Number).IsEmpty().Or.WhenParsedInto<int>();

        await Assert.That(parsed).IsEqualTo(123);
        await Assert.That(async () => await Assert.That(Number).IsEmpty().Or.WhenParsedInto<int>().IsEqualTo(9)).Throws<AssertionException>();
    }

    [Test]
    public async Task Or_Passes_When_Only_The_Property_Passes()
    {
        await Assert.That(Number).IsEmpty().Or.HasProperty(x => x.Length).IsEqualTo(3);
        await Assert.That(async () => await Assert.That(Number).IsEmpty().Or.HasProperty(x => x.Length).IsEqualTo(9)).Throws<AssertionException>();
    }

    [Test]
    public async Task And_Still_Fails_On_The_Previous_Assertion()
    {
        await Assert.That(async () => await Assert.That(Number).IsEmpty().And.WhenParsedInto<int>().IsEqualTo(123))
            .Throws<AssertionException>().WithMessageContaining("to be empty");
        await Assert.That(async () => await Assert.That(Number).IsEqualTo("xyz").And.HasProperty(x => x.Length).IsEqualTo(3))
            .Throws<AssertionException>().WithMessageContaining("xyz");
    }

    [Test]
    public async Task HasProperty_Reports_Its_Failure_Once_Inside_Assert_Multiple()
    {
        var exception = await Assert.That(async () =>
        {
            using (Assert.Multiple())
            {
                await Assert.That(Number).IsNotEmpty().And.HasProperty(x => x.Length).IsEqualTo(9);
            }
        }).Throws<AssertionException>();

        await Assert.That(exception!.Message.Split("to be equal to 9").Length - 1).IsEqualTo(1);
    }
}
