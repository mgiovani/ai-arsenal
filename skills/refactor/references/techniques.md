# Refactoring techniques & safety practices

Step-by-step recipes for the common techniques, the full catalog for the rest, and the safety practices that apply to all of them.

## Contents

- [Common recipes](#common-recipes)
  - [Extract method](#extract-method)
  - [Extract class](#extract-class)
  - [Rename (variable, method, class)](#rename-variable-method-class)
  - [Move function/class](#move-functionclass)
  - [Simplify conditional](#simplify-conditional)
  - [Remove duplication](#remove-duplication)
  - [Inline method/variable](#inline-methodvariable)
  - [Replace magic numbers/strings with constants](#replace-magic-numbersstrings-with-constants)
  - [Decompose large function](#decompose-large-function)
- [Full technique catalog](#full-technique-catalog)
  - [Composing methods](#composing-methods)
  - [Moving features between objects](#moving-features-between-objects)
  - [Organizing data](#organizing-data)
  - [Simplifying conditional expressions](#simplifying-conditional-expressions)
  - [Simplifying method calls](#simplifying-method-calls)
  - [Dealing with generalization](#dealing-with-generalization)
- [Safety practices](#safety-practices)
  - [The golden rule](#the-golden-rule)
  - [Pre-refactoring checklist](#pre-refactoring-checklist)
  - [When to write characterization tests](#when-to-write-characterization-tests)
  - [Characterization test naming](#characterization-test-naming)
  - [When to abort a refactoring](#when-to-abort-a-refactoring)
  - [Red flags during refactoring](#red-flags-during-refactoring)
- [Language-specific notes](#language-specific-notes)
  - [Python](#python)
  - [JavaScript/TypeScript](#javascripttypescript)
  - [Go](#go)
  - [Java/Kotlin](#javakotlin)
- [Commit message examples](#commit-message-examples)

## Common recipes

### Extract method

Reach for this when a code fragment can be grouped together and given a meaningful name, or when a method has grown to do too many things.

1. Identify the code to extract
2. Create a new method with the extracted code, choosing parameters from the variables the fragment actually uses
3. Run tests
4. Replace the original code with a call to the new method
5. Run tests again
6. Clean up: remove any intermediate variables no longer needed
7. Confirm the suite still passes

Watch for: variables modified inside the fragment need to come back out, either returned or passed by reference; side effects (I/O, mutations) have to happen in the exact same order as before; and exception-handling scope can shift once code moves into its own method.

**Example (Python)**:
```python
# Before
def process_order(order):
    # validate
    if not order.items:
        raise ValueError("Empty order")
    if order.total < 0:
        raise ValueError("Invalid total")
    # calculate discount
    discount = 0
    if order.total > 100:
        discount = order.total * 0.1
    order.total -= discount
    # save
    db.save(order)

# After - Step 1: Create validate_order
def validate_order(order):
    if not order.items:
        raise ValueError("Empty order")
    if order.total < 0:
        raise ValueError("Invalid total")

# After - Step 2: Create apply_discount
def apply_discount(order):
    discount = 0
    if order.total > 100:
        discount = order.total * 0.1
    order.total -= discount

# After - Step 3: Simplified process_order
def process_order(order):
    validate_order(order)
    apply_discount(order)
    db.save(order)
```

### Extract class

Use this when a class has taken on responsibilities that really belong to separate concerns.

1. Identify the cohesive subset of fields and methods to pull out
2. Create the new class around that subset
3. Run tests
4. Add a reference from the old class to the new one
5. Delegate method calls from the old class to the new class
6. Run tests
7. Update external callers to use the new class directly, if that's warranted
8. Run tests
9. Once every caller has moved, remove the now-unneeded delegating methods from the old class
10. Run the suite one more time

Watch out for shared mutable state carried over between the old and new class. Serialization or deserialization paths may quietly break, and inheritance hierarchies could be affected by the split too.

### Rename (variable, method, class)

Do this when a name no longer communicates what the thing actually does.

1. If the language and tooling support it, use IDE/tool rename refactoring
2. Otherwise, add the new name alongside the old one (an alias or wrapper works, so does a re-export)
3. Run tests
4. Update callers to the new name one file at a time, testing between each
5. Run tests after each file
6. Remove the old name
7. Run tests one last time

Dynamic references (strings, reflection) won't show up in a search, so double-check for those. External consumers may still depend on the old name, and serialized data can have the old name baked into it.

### Move function/class

Applies when a function or class sits in the wrong module: it really belongs closer to its primary consumers or related code.

1. Copy the function/class to the target module
2. Add a re-export from the source module, which keeps backward compatibility intact
3. Run tests
4. Update callers one at a time to import from the new location
5. Run tests after each caller update
6. Once every caller has switched over, remove the re-export from the source
7. Run tests

Risks here include circular import or dependency issues, path-dependent code such as logging or error messages that embed module names, and build system or bundler configuration that may need updating.

### Simplify conditional

Worth doing whenever conditional logic has become hard to follow.

1. Extract the condition into a well-named boolean variable or method
2. Run tests
3. Simplify the logic itself: apply De Morgan's laws, reach for guard clauses, or return early
4. Run tests
5. If nested conditionals remain, go back to step 1

Common simplifications: replacing nested if/else with guard clauses (early return), replacing complex boolean expressions with named methods, and consolidating duplicate conditional fragments.

### Remove duplication

Applies when the same or very similar code shows up in multiple places.

1. Identify the duplicated pattern across every location it appears
2. Work out the minimal abstraction that captures the shared behavior
3. Create the shared function or method (a class, if that fits better)
4. Run tests
5. Point the first occurrence at the shared code
6. Run tests
7. Do the same for the next occurrence
8. Run tests
9. Repeat until every occurrence is converted, testing after each one

Apparent duplication can turn out to hide subtle differences, so verify before abstracting. Follow the [rule of three](https://refactoring.guru/refactoring/when): tolerate the second copy, refactor at the third. An explicit request to merge two copies overrides it. The rule of three is about copies across call sites: a fragment repeated in every branch of one conditional is moved out even with two branches. The shared abstraction may also need parameterizing to absorb slight variations between call sites.

### Inline method/variable

Fits when a method body or variable adds no clarity beyond its own name, or when the indirection isn't earning its keep.

1. Verify the method/variable isn't overridden in any subclass
2. Replace one call site with the method body or variable value
3. Run tests
4. Repeat for the remaining call sites
5. Run tests
6. Remove the method/variable declaration
7. Run tests

### Replace magic numbers/strings with constants

Use when literal values show up in code with no explanation of what they mean.

1. Create a named constant with the value
2. Run tests
3. Replace one occurrence with the constant reference
4. Run tests
5. Repeat for the remaining occurrences
6. Run tests

### Decompose large function

Reach for this when a function has grown past roughly 50 lines or mixes multiple levels of abstraction.

1. Identify the logical sections within the function, often already marked off by comments
2. Apply "Extract method" to the first section
3. Run tests
4. Apply "Extract method" to the next section
5. Run tests
6. Keep going until the original function reads as a high-level summary
7. Run tests

## Full technique catalog

All 66 techniques from the [refactoring.guru catalog](https://refactoring.guru/refactoring/catalog), paraphrased; each links to its page. Run the tests after every move listed. **(!)** marks techniques that can change observable behavior: pin that behavior with a characterization test first, and if it has to change, it is not a refactoring.

For any change to a signature or name, use the same safe sequence: add the new form, make the old one call it, move callers one at a time, delete the old one. If the old one is public API, deprecate it instead of deleting it.

### Composing methods

| Technique | Use when | Key moves | Watch for |
|---|---|---|---|
| [Extract Method](https://refactoring.guru/extract-method) | A fragment deserves a name | See the recipe above | Locals changed inside must be returned |
| [Inline Method](https://refactoring.guru/inline-method) | The body is as clear as the name | See the recipe above | Never when subclasses override it |
| [Extract Variable](https://refactoring.guru/extract-variable) **(!)** | An expression is hard to read | Name each part in a local | `a() \|\| b()` stops short-circuiting: `b()` now always runs |
| [Inline Temp](https://refactoring.guru/inline-temp) **(!)** | A local only holds a simple expression | Replace uses with the expression, delete the local | The local may cache a costly or side-effecting call |
| [Replace Temp with Query](https://refactoring.guru/replace-temp-with-query) **(!)** | A local blocks extraction or is recomputed elsewhere | Check it is assigned once, extract the expression, call it | No side effects, and its inputs must not change between the old assignment and any use; costly or non-deterministic expressions |
| [Split Temporary Variable](https://refactoring.guru/split-temporary-variable) | One local is reused for different values | One well-named variable per value | Loop counters and accumulators are fine as they are |
| [Remove Assignments to Parameters](https://refactoring.guru/remove-assignments-to-parameters) | A parameter is reassigned | Copy it to a local and use that | By-reference parameters: the caller may rely on the write |
| [Replace Method with Method Object](https://refactoring.guru/replace-method-with-method-object) | Tangled locals block Extract Method | New class, locals become fields, then extract freely | Adds a class: the last resort for a long method |
| [Substitute Algorithm](https://refactoring.guru/substitute-algorithm) **(!)** | A clearer algorithm gives the same result | Simplify the old one, write the new one beside it, compare outputs, delete the old one | Edge cases, ordering, rounding |

### Moving features between objects

| Technique | Use when | Key moves | Watch for |
|---|---|---|---|
| [Move Method](https://refactoring.guru/move-method) | Another class uses it more | Check what it depends on, create it there, delegate from the old place, then delete | Overrides in super- or subclasses |
| [Move Field](https://refactoring.guru/move-field) | Another class uses it more | Encapsulate it, create it there, redirect accesses, delete | Serialized or persisted fields |
| [Extract Class](https://refactoring.guru/extract-class) | One class does two jobs | See the recipe above | Keep the link one-way; overdoing it leads to Inline Class |
| [Inline Class](https://refactoring.guru/inline-class) | A class does almost nothing | Mirror its members on the recipient, redirect callers, move the bodies, delete | External users of the class |
| [Hide Delegate](https://refactoring.guru/hide-delegate) | Clients reach B through A | Add delegating methods on A, move clients, drop the B accessor | Too many delegates make A a Middle Man |
| [Remove Middle Man](https://refactoring.guru/remove-middle-man) | A class mostly forwards | Expose the delegate, call it directly, delete the forwards | Forwards that exist to block a dependency |
| [Introduce Foreign Method](https://refactoring.guru/introduce-foreign-method) | A library class lacks one method | Put a helper in the client taking the library object | Used in several places: go to Local Extension |
| [Introduce Local Extension](https://refactoring.guru/introduce-local-extension) | A library class lacks several methods | Subclass or wrap it, add a converting constructor, move the helpers in | Prefer the language's extension methods if it has them |

### Organizing data

| Technique | Use when | Key moves | Watch for |
|---|---|---|---|
| [Self Encapsulate Field](https://refactoring.guru/self-encapsulate-field) | Subclasses or lazy setup need to intercept access | Add accessors, use them inside the class too | Noise if nothing needs it |
| [Replace Data Value with Object](https://refactoring.guru/replace-data-value-with-object) | A field has its own rules or data | New immutable class, wrap in the setter, unwrap in the getter | Equality and serialization |
| [Change Value to Reference](https://refactoring.guru/change-value-to-reference) **(!)** | Many equal copies should be one shared object | Factory method plus a registry that returns the stored instance | Lifecycle, shared mutation |
| [Change Reference to Value](https://refactoring.guru/change-reference-to-value) **(!)** | A small, rarely changing shared object | Make it immutable, add equality, make the constructor public | Code comparing by identity |
| [Replace Array with Object](https://refactoring.guru/replace-array-with-object) | Array positions or string keys carry meaning | Wrap the array, add named accessors, then replace it with fields | Code that iterates over it |
| [Duplicate Observed Data](https://refactoring.guru/duplicate-observed-data) | Domain data lives in GUI classes | Domain class plus Observer sync | Update loops; does not apply as is to request-scoped web apps |
| [Change Unidirectional Association to Bidirectional](https://refactoring.guru/change-unidirectional-association-to-bidirectional) | Both classes truly need each other | Pick one owner that updates both sides | Couples the classes: try passing an argument first |
| [Change Bidirectional Association to Unidirectional](https://refactoring.guru/change-bidirectional-association-to-unidirectional) | One side does not need the link | Replace the field with a parameter or lookup, delete it | Hidden readers of the field |
| [Replace Magic Number with Symbolic Constant](https://refactoring.guru/replace-magic-number-with-symbolic-constant) | A literal has a meaning | See the recipe above | Equal numbers can mean different things |
| [Encapsulate Field](https://refactoring.guru/encapsulate-field) | A field is public | Add accessors, redirect uses, make it private | Hot paths; in Python and similar, add a property only when needed |
| [Encapsulate Collection](https://refactoring.guru/encapsulate-collection) **(!)** | A getter hands out a mutable collection | Add add/remove methods, move callers, return a read-only view | Callers that mutate the returned collection |
| [Replace Type Code with Class](https://refactoring.guru/replace-type-code-with-class) | A code only labels, no branch depends on it | An enum or small type class | Stored or serialized values must stay the same |
| [Replace Type Code with Subclasses](https://refactoring.guru/replace-type-code-with-subclasses) | A code drives branches and is fixed at creation | Factory method, one subclass per value, push behavior down | Not if the code changes later or a hierarchy already exists |
| [Replace Type Code with State/Strategy](https://refactoring.guru/replace-type-code-with-state-strategy) | A code drives branches and can change, or subclassing is taken | State object behind the field, move branches into it | Too many classes for a simple code |
| [Replace Subclass with Fields](https://refactoring.guru/replace-subclass-with-fields) | Subclasses differ only in constants | Factory methods, constants become parent fields, delete the subclasses | `instanceof` checks on the subclasses |

### Simplifying conditional expressions

| Technique | Use when | Key moves | Watch for |
|---|---|---|---|
| [Decompose Conditional](https://refactoring.guru/decompose-conditional) | Condition and branches are complex | Extract the condition, then each branch | |
| [Consolidate Conditional Expression](https://refactoring.guru/consolidate-conditional-expression) | Several checks give the same result | Join with and/or, extract with a name | Side effects inside the conditions |
| [Consolidate Duplicate Conditional Fragments](https://refactoring.guru/consolidate-duplicate-conditional-fragments) | The same code sits in every branch | Move it before or after the conditional | Whether moving it past other code changes the result |
| [Remove Control Flag](https://refactoring.guru/remove-control-flag) | A boolean steers a loop | Use `break`, `continue` or `return` | Code after the flag check in the same iteration |
| [Replace Nested Conditional with Guard Clauses](https://refactoring.guru/replace-nested-conditional-with-guard-clauses) | The normal path is buried | Move special cases to early exits at the top | Order of checks, cleanup skipped by early return |
| [Replace Conditional with Polymorphism](https://refactoring.guru/replace-conditional-with-polymorphism) | Branches on type repeat across methods | Build the hierarchy first, move one branch at a time into it | Simple or single switches: see `design-patterns.md` |
| [Introduce Null Object](https://refactoring.guru/introduce-null-object) **(!)** | Null checks with the same default everywhere | Add the null variant, then return it and update every null check in the same step | A leftover null check now takes the other branch; one more class; can hide real errors |
| [Introduce Assertion](https://refactoring.guru/introduce-assertion) **(!)** | Code silently assumes a condition | Assert it | No side effects in the condition; some builds strip assertions. Only for programmer errors. If users can trigger it, that is an exception and a behavior change |

### Simplifying method calls

| Technique | Use when | Key moves | Watch for |
|---|---|---|---|
| [Rename Method](https://refactoring.guru/rename-method) | The name does not say what it does | See the recipe above | Overrides, dynamic lookups |
| [Add Parameter](https://refactoring.guru/add-parameter) | A method lacks data it needs | Safe sequence above | Leads to Long Parameter List: could the data live on the object? |
| [Remove Parameter](https://refactoring.guru/remove-parameter) | A parameter is unused | Safe sequence above | Another implementation in the hierarchy may use it; keep argument expressions that have side effects |
| [Separate Query from Modifier](https://refactoring.guru/separate-query-from-modifier) **(!)** | A method returns a value and changes state | Create the query; at each site call the two in the order that gives the original result; make the modifier return nothing | Whether the old value was read before or after the change; atomic or locked operations (`pop`, rows deleted, counters) stay whole |
| [Parameterize Method](https://refactoring.guru/parameterize-method) | Methods differ only by a value | One method with a parameter, redirect, delete | Do not add a boolean that switches behavior |
| [Replace Parameter with Explicit Methods](https://refactoring.guru/replace-parameter-with-explicit-methods) | A parameter picks which part runs | One method per variant | Not worth it if the method is stable |
| [Preserve Whole Object](https://refactoring.guru/preserve-whole-object) | Several values from one object are passed | Pass the object | Ties the method to that type |
| [Replace Parameter with Method Call](https://refactoring.guru/replace-parameter-with-method-call) **(!)** | The callee could get the value itself | Move the query inside, remove the parameter | Every caller must pass exactly that call's result; it now runs at a different time or more often; loses a test seam |
| [Introduce Parameter Object](https://refactoring.guru/introduce-parameter-object) | The same parameters travel together | Immutable class, add it, move parameters over one by one | Move related behavior in too, or it is only a Data Class |
| [Remove Setting Method](https://refactoring.guru/remove-setting-method) | A field must not change after creation | Set it in the constructor, delete the setter | ORMs and deserializers that need the setter |
| [Hide Method](https://refactoring.guru/hide-method) | Nobody outside uses it | Reduce its visibility | Reflection, tests, external consumers |
| [Replace Constructor with Factory Method](https://refactoring.guru/replace-constructor-with-factory-method) | Construction must choose a class or reuse an instance | Factory calls the constructor, move callers, hide the constructor | Frameworks that need a public constructor |
| [Replace Error Code with Exception](https://refactoring.guru/replace-error-code-with-exception) **(!)** | A special return value means failure | One code at a time: change the throw and every caller's check in the same step | Changes the contract: internal callers only, all in one change |
| [Replace Exception with Test](https://refactoring.guru/replace-exception-with-test) **(!)** | An exception stands in for a simple check | Check first, then drop the try/catch | Races: check-then-act on files or shared data needs the exception |

### Dealing with generalization

| Technique | Use when | Key moves | Watch for |
|---|---|---|---|
| [Pull Up Field](https://refactoring.guru/pull-up-field) | Siblings hold the same field | Align names, declare in the parent, remove from children | Same name with a different meaning |
| [Pull Up Method](https://refactoring.guru/pull-up-method) | Siblings do the same work | Make the bodies identical, move up, abstract what differs | Uses of child-only members |
| [Pull Up Constructor Body](https://refactoring.guru/pull-up-constructor-body) | Constructors start the same | Move the common start to the parent constructor | Initialization order |
| [Push Down Field](https://refactoring.guru/push-down-field) | Only some subclasses use it | Declare there, remove from the parent | Uses through the parent type |
| [Push Down Method](https://refactoring.guru/push-down-method) | Only some subclasses use it | Copy down, remove from the parent | Calls through the parent type |
| [Extract Subclass](https://refactoring.guru/extract-subclass) | Features used only in some cases | Create it, redirect construction, push methods then fields | Two independent dimensions: use composition |
| [Extract Superclass](https://refactoring.guru/extract-superclass) | Two classes share fields and methods | Abstract parent, pull up fields first, then methods | Impossible if a parent exists; prefer composition for loose similarity |
| [Extract Interface](https://refactoring.guru/extract-interface) | Clients use the same slice of a class | Declare the slice, implement it, retype clients | Not for a single implementation with no second client |
| [Collapse Hierarchy](https://refactoring.guru/collapse-hierarchy) | Parent and child are nearly the same | Pull up or push down everything, retarget uses, delete one | Other subclasses inheriting something wrong for them |
| [Form Template Method](https://refactoring.guru/form-template-method) | Siblings run the same steps in the same order | Split into steps, align names, pull up equal steps and the skeleton | See Template Method in `design-patterns.md` |
| [Replace Inheritance with Delegation](https://refactoring.guru/replace-inheritance-with-delegation) **(!)** | A subclass uses only part of its parent | Hold the parent in a field, forward what is used, drop the inheritance | Code using it as the parent type; parent methods that call an override no longer reach this class |
| [Replace Delegation with Inheritance](https://refactoring.guru/replace-delegation-with-inheritance) | A class forwards every method of its delegate | Inherit, delete the forwards, drop the field | Only if it forwards all of them and has no parent |

## Safety practices

### The golden rule

Every refactoring step must end with passing tests. If tests fail after a change, that change introduced a behavioral difference. Either revert and find a smaller step, or, only if the test was checking an implementation detail rather than behavior, fix the test itself.

### Pre-refactoring checklist

- [ ] Read and understand all the target code
- [ ] Identify all callers and dependents
- [ ] Run the full test suite and record the baseline
- [ ] Assess test coverage, adding characterization tests for any gaps
- [ ] Plan incremental steps that are each independently verifiable
- [ ] Get approval first if the scope is large (more than 5 files, or public API changes)

### When to write characterization tests

Write them when the target code has no existing tests, when existing tests only cover the happy path, or when error handling and edge cases go untested. The same goes for uncovered side effects (file I/O, database access, network calls) and for complex conditional logic with untested branches.

Skip them when existing tests already cover the target code thoroughly, the refactoring is trivially safe (a plain rename via search-and-replace), or the change is confined to a single function that's already well tested.

### Characterization test naming

Use a consistent prefix so these tests stand out from the rest of the suite:
- Python: `test_char_<behavior_description>`
- JavaScript: `describe('characterization: <module>')` or `it('char: <behavior>')`
- Go: `TestChar_<BehaviorDescription>`

### When to abort a refactoring

Stop and reassess if tests keep failing for reasons that aren't clear, or if the change cascades to far more files than expected. The same applies when circular dependencies surface that would require architectural changes, when the "refactoring" has quietly turned into a redesign that changes behavior, or when external consumers would be affected in ways you can't fully predict.

### Red flags during refactoring

| Signal | What it means |
|--------|----------------|
| A test needs changing to pass | Likely a behavioral change, not a refactoring |
| A new test is needed for new behavior | Definitely not a refactoring: stop |
| "While I'm here" changes creep in | Scope creep; resist fixing unrelated issues |
| Performance assumptions are shifting | Verify benchmarks if the code is performance-critical |

## Language-specific notes

### Python
- Use `pytest --tb=short` for quick feedback during incremental changes
- `ruff check --fix` can handle import reordering after moves
- Watch for `__all__` exports when moving public API
- Decorators may mask the actual function signature

### JavaScript/TypeScript
- Use named exports to make rename refactoring safer
- Watch for `default` exports (harder to track callers)
- Bundle tree-shaking may be affected by code reorganization
- TypeScript interfaces provide safety during structural changes

### Go
- Exported vs unexported (capitalization) makes API surface explicit
- `go vet` and `staticcheck` catch many refactoring errors
- Interface satisfaction is implicit: moving methods may break interface compliance

### Java/Kotlin
- IDE refactoring tools are mature, prefer them when available
- Watch for reflection-based access (Spring annotations, serialization)
- Sealed classes/interfaces limit the impact of hierarchy changes

## Commit message examples

```
refactor: extract validation logic from OrderProcessor

Moved order validation into dedicated OrderValidator class to improve
separation of concerns. OrderProcessor now delegates to OrderValidator
for all input validation.

- Extracted 3 validation methods into OrderValidator
- Updated 5 callers to use OrderValidator directly
- Added characterization tests for edge cases

No behavioral changes.
```

```
refactor(auth): simplify token refresh conditional logic

Replaced nested if/else chain with guard clauses and extracted
isTokenExpired() helper. Reduces cyclomatic complexity from 8 to 3.

No behavioral changes.
```

```
refactor: consolidate duplicate email formatting across modules

Extracted shared formatEmailAddress() from UserService, NotificationService,
and ReportGenerator. All three modules now use the shared utility.

- Created email_utils.py with formatEmailAddress()
- Added characterization tests for all formatting edge cases
- Updated imports in 3 modules

No behavioral changes.
```
