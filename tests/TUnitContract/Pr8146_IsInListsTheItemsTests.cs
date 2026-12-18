using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #8146: IsIn and IsNotIn list the items when they fail, where they named the type of the collection
// ("Expected to satisfy IsIn(System.String[])"). The result is still the one of Enumerable.Contains, and a lazy sequence
// is read once and no further than Contains reads it, so the list shows the items that were compared. Runtime.
internal sealed class Pr8146_IsInListsTheItemsTests
{
    [Test]
    public async Task The_Items_Are_Listed()
    {
        var value = "c";
        var numbers = new List<int> { 1, 2, 3 };

        await FailsWith(async () => await Assert.That(value).IsIn("a", "b"), "to be in the collection", "c is not in [a, b]");
        await FailsWith(async () => await Assert.That(value).IsNotIn("c", "d"), "to not be in the collection", "c is in [c, d]");
        await FailsWith(async () => await Assert.That(numbers.Count + 2).IsIn(numbers.Select(n => n * 10)), "to be in the collection", "5 is not in [10, 20, 30]");
        await FailsWith(async () => await Assert.That(numbers.Count).IsNotIn(Counted(numbers)), "to not be in the collection", "3 is in [1, 2, 3, ...]");
    }

    [Test]
    public async Task A_Lazy_Sequence_Is_Read_Once_And_No_Further_Than_The_Value()
    {
        var reads = new List<int>();
        var two = 2;
        var nine = 9;

        await Assert.That(two).IsIn(Recorded(reads));
        await Assert.That(reads).IsEquivalentTo([1, 2]);

        reads.Clear();
        await FailsWith(async () => await Assert.That(nine).IsIn(Recorded(reads)), "to be in the collection", "9 is not in [1, 2, 3]");
        await Assert.That(reads).IsEquivalentTo([1, 2, 3]);
    }

    [Test]
    public async Task The_Result_Is_The_One_Of_Contains()
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "Ann" };
        var name = names.First().ToUpperInvariant();

        foreach (var query in new IEnumerable<string>[] { names, names.OrderBy(n => n), names.Distinct(), names.Select(n => n) })
        {
            if (query.Contains(name))
            {
                await Assert.That(name).IsIn(query);
            }
            else
            {
                await Assert.That(name).IsNotIn(query);
            }
        }
    }

    private static IEnumerable<int> Counted(IEnumerable<int> items)
    {
        foreach (var item in items)
        {
            yield return item;
        }
    }

    private static IEnumerable<int> Recorded(List<int> reads)
    {
        for (var i = 1; i <= 3; i++)
        {
            reads.Add(i);
            yield return i;
        }
    }

    private static async Task FailsWith(Func<Task> assertion, string expectation, string actual)
    {
        var failure = await Assert.That(assertion).Throws<AssertionException>();
        var lines = failure!.Message.Split('\n').Select(line => line.TrimEnd('\r')).ToArray();

        await Assert.That(lines[0]).IsEqualTo($"Expected {expectation}");
        await Assert.That(lines[1]).IsEqualTo($"but {actual}");
    }
}
