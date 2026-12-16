using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #8007: an assertion that runs other assertions (Count(item => ...), All().Satisfy(...), Satisfies(...),
// WaitsFor(...), .Or.Member(...)) sees their failures inside Assert.Multiple. The inner failure was collected instead of
// thrown, so it was taken for a pass: counts were wrong, .Or failed although a side passed, and WaitsFor stopped waiting.
// Each behaves as outside, and every failing statement is still collected once. Runtime.
internal sealed class Pr8007_InnerAssertionsInMultipleTests
{
    private static readonly List<string> Fruits = ["apple", "banana", "blueberry", "cherry"];
    private static readonly Version Two = new(2, 1);

    [Test]
    public async Task Passing_Chains_Pass()
    {
        using (Assert.Multiple())
        {
            await Assert.That(Fruits).Count(fruit => fruit.StartsWith("b")).IsEqualTo(2);
            await Assert.That(Fruits).All().Satisfy(fruit => fruit.StartsWith("b")).Or.Contains("apple");
            await Assert.That(Two).Member(x => x.Major, major => major.IsEqualTo(9)).Or.IsNotNull();
            await Assert.That(Two).IsNull().Or.Member(x => x.Major, major => major.IsEqualTo(2));
        }
    }

    [Test]
    public async Task WaitsFor_Keeps_Polling()
    {
        var reads = 0;
        Func<int> read = () => Interlocked.Increment(ref reads);

        using (Assert.Multiple())
        {
            await Assert.That(read).WaitsFor(value => value.IsGreaterThanOrEqualTo(3), TimeSpan.FromSeconds(30), TimeSpan.FromMilliseconds(1));
        }

        await Assert.That(reads).IsGreaterThanOrEqualTo(3);
    }

    [Test]
    public async Task A_Failure_Reads_The_Same_As_Outside()
    {
        Func<Task> failing = async () => await Assert.That(Fruits).All().Satisfy(fruit => fruit.StartsWith("b"));

        var outside = await Assert.That(failing).Throws<AssertionException>();
        var inside = await Assert.That(async () =>
        {
            using (Assert.Multiple())
            {
                await failing();
            }
        }).Throws<AssertionException>();

        await Assert.That(inside!.Message).IsEqualTo(outside!.Message);
    }

    [Test]
    public async Task Every_Failing_Statement_Is_Collected_Once()
    {
        var exception = await Assert.That(async () =>
        {
            using (Assert.Multiple())
            {
                await Assert.That(Fruits).All().Satisfy(fruit => fruit.StartsWith("b"));
                await Assert.That(Fruits).Count(fruit => fruit.StartsWith("b")).IsEqualTo(3);
                await Assert.That(Two).Member(x => x.Major, major => major.IsEqualTo(9)).Or.IsNull();
            }
        }).Throws<AssertionException>();

        var collected = await Assert.That(exception!.InnerException).IsTypeOf<AggregateException>();
        await Assert.That(collected!.InnerExceptions).Count().IsEqualTo(3);
    }
}
