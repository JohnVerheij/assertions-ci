using System.Globalization;
using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #8080: WaitsFor(...) after Member(...), IsTypeOf<T>(), IsNotNull() or WhenParsedInto<T>() reads the delegate
// again on every attempt; it checked the first value until its timeout. A read that fails or never completes fails the
// attempt instead of passing on a default value or hanging, a read it gave up on no longer changes the awaited value,
// and a token canceled during the last attempt is a cancellation. After a failed IsTypeOf<T>() or IsAssignableTo<T>(),
// what follows .Or no longer checks the cast exception or the default value. Runtime; no test depends on timing, the
// long timeouts only bound a hang.
internal sealed class Pr8080_WaitsForRereadsTests
{
    private static readonly TimeSpan Timeout = TimeSpan.FromSeconds(30);
    private static readonly TimeSpan ShortTimeout = TimeSpan.FromSeconds(1);
    private static readonly TimeSpan Interval = TimeSpan.FromMilliseconds(5);
    private static readonly object Five = 5;

    [Test]
    public async Task A_Mapped_Value_Is_Read_Again_On_Every_Attempt()
    {
        var versions = 0;
        await Assert.That(() => new Version(Next(ref versions), 0))
            .Member(x => x.Major, major => major.WaitsFor(value => value.IsEqualTo(3), Timeout, Interval));

        var objects = 0;
        int typed = await Assert.That(() => (object) Next(ref objects)).IsTypeOf<int>()
            .And.WaitsFor(value => value.IsEqualTo(3), Timeout, Interval);

        var texts = 0;
        await Assert.That(() => Task.FromResult(Next(ref texts).ToString(CultureInfo.InvariantCulture))).WhenParsedInto<int>()
            .And.WaitsFor(value => value.IsEqualTo(3), Timeout, Interval);

        await Assert.That(typed).IsEqualTo(3);
    }

    [Test]
    public async Task The_Item_Of_HasSingleItem_Is_Not_Read_From_The_Collection_Again()
    {
        var reads = 0;
        var item = new Pr8080Counter();
        IEnumerable<Pr8080Counter> Once()
        {
            reads++;
            yield return item;
        }

        await Assert.That(Once()).HasSingleItem().Item
            .Member(x => x.Next, next => next.WaitsFor(value => value.IsGreaterThanOrEqualTo(3), Timeout, Interval));

        await Assert.That(reads).IsEqualTo(1);
    }

    [Test]
    [Timeout(60_000)]
    public async Task A_Read_That_Never_Completes_Ends_At_The_Timeout(CancellationToken cancellationToken)
    {
        var reads = 0;
        var never = new TaskCompletionSource<int>();
        Task<int> Read() => ++reads == 1 ? Task.FromResult(1) : never.Task;

        await Assert.That(async () => await Assert.That(() => Read()).WaitsFor(value => value.IsEqualTo(2), ShortTimeout, Interval, cancellationToken))
            .Throws<AssertionException>().WithMessageContaining("still being evaluated when the timeout ran out");
    }

    [Test]
    [Timeout(60_000)]
    public async Task A_Read_It_Gave_Up_On_Does_Not_Replace_The_Value_That_Passed(CancellationToken cancellationToken)
    {
        var reads = 0;
        var late = new TaskCompletionSource<int>();
        Task<int> Read() => ++reads == 2 ? late.Task : Task.FromResult(reads);

        var value = await Assert.That(() => Read())
            .WaitsFor(number => number.IsEqualTo(99), ShortTimeout, Interval, cancellationToken)
            .Or.WaitsFor(number =>
            {
                late.TrySetResult(2);
                return number.IsEqualTo(3);
            }, Timeout, Interval, cancellationToken);

        await Assert.That(value).IsEqualTo(3);
    }

    [Test]
    public async Task A_Token_Canceled_During_The_Last_Attempt_Is_A_Cancellation()
    {
        var reads = 0;
        using var cancellation = new CancellationTokenSource();
        int Read()
        {
            if (++reads == 2)
            {
                cancellation.Cancel();
            }

            return 1;
        }

        // The interval leaves no time for a second attempt.
        await Assert.That(async () => await Assert.That(() => Read()).WaitsFor(value => value.IsEqualTo(2), Timeout, Timeout, cancellation.Token))
            .Throws<OperationCanceledException>();
    }

    [Test]
    public async Task A_Key_That_Disappears_Does_Not_Pass_As_The_Default_Value()
    {
        var reads = 0;
        IReadOnlyDictionary<string, int> Read() => ++reads == 1 ? new Dictionary<string, int> { ["a"] = 5 } : new Dictionary<string, int>();

        await Assert.That(async () => await Assert.That(() => new Pr8080Settings(Read()))
                .Member(x => x.Values, values => values.ContainsKey("a").And.Value.WaitsFor(value => value.IsEqualTo(0), ShortTimeout, Interval)))
            .Throws<AssertionException>();
    }

    [Test]
    public async Task A_Failed_Conversion_Leaves_No_Value_For_What_Follows_Or()
    {
        await Assert.That(async () => await Assert.That(Five).IsTypeOf<string>().Or.IsAssignableTo<Exception>())
            .Throws<AssertionException>().WithMessageContaining("the value could not be converted");
        await Assert.That(async () => await Assert.That(Five).IsAssignableTo<string>().Or.IsNull()).Throws<AssertionException>();

        object? nothing = null;
        await Assert.That(nothing).IsAssignableTo<string>().Or.IsNull();
    }

    // 1, 2, 3, 3, ...: ready on the third read.
    private static int Next(ref int reads) => Math.Min(++reads, 3);
}

// A member whose value changes by itself.
internal sealed class Pr8080Counter
{
    private int _reads;

    public int Next => ++_reads;
}

internal sealed record Pr8080Settings(IReadOnlyDictionary<string, int> Values);
