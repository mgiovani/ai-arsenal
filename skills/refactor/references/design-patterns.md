# Design patterns as refactoring targets

Which pattern, if any, a refactoring should end at. Paraphrased from the [refactoring.guru pattern catalog](https://refactoring.guru/design-patterns/catalog); each pattern links to its page. The "Refactor toward it with" column names techniques from `techniques.md`.

## Contents

- [The gate](#the-gate)
- [Quick lookup by smell](#quick-lookup-by-smell)
- [Creational](#creational)
- [Structural](#structural)
- [Behavioral](#behavioral)
- [Patterns that get confused](#patterns-that-get-confused)

## The gate

A pattern is one possible end point of a refactoring, never its goal. Unneeded patterns are a [known failure](https://refactoring.guru/design-patterns/criticism): people apply them where simpler code does the job. Introduce one only when every answer is yes:

1. Is the pain visible in the code now, with `file:line` evidence? "We may need it later" is a no.
2. Are there at least three variants or call sites, or did the user ask for this pattern by name? A two-branch `if` is a no.
3. Did you rule out a plain technique (Extract Method, guard clauses, a parameter object, a lookup map)?
4. Did you rule out what the repo, language or framework already has? Reuse an existing helper, event emitter or middleware chain.
5. Does it remove more complexity than the types and files it adds?
6. Can you get there in behavior-preserving steps, with tests green after each?

Any no: use the plain technique, and say in the summary which pattern you rejected and why. If the pattern would change a public API or touch more than 5 files, confirm with the user first.

**Use the language's lightest form.** Many patterns shrink in modern languages: Strategy and Command are often a function or a map of functions, State a discriminated union plus a transition function, Decorator a higher-order function, Iterator a generator, Builder keyword arguments, Singleton a module-level instance. Write classes only when the variants carry state or several methods each.

For code samples, append `/<language>/example` to the pattern's page, for example `https://refactoring.guru/design-patterns/strategy/python/example`.

## Quick lookup by smell

| Pain in the code | Consider | Plain alternative to try first |
|---|---|---|
| Conditional picks an algorithm by type or mode | Strategy | Map of key to function |
| Behavior depends on a status that changes over time | State | Discriminated union and one transition function |
| Same steps in several classes, details differ | Template Method | Shared function taking the differing step as an argument |
| Repeated "is it null" checks on a collaborator | Null Object | A default value |
| The same type switch at every creation site | Factory Method | One creation function |
| Constructor with many optional arguments | Builder | Parameter object, keyword arguments |
| Vendor types leak through the code | Adapter | One wrapper module |
| Many callers repeat the same multi-step subsystem setup | Facade | One function |
| Same guard sequence copied into each handler | Chain of Responsibility | The framework's middleware |
| Logging, caching or retry copied around calls | Decorator or Proxy | Higher-order function |
| Subclass count multiplies along two dimensions | Bridge | Composition with one field |
| Objects all call each other directly | Mediator | Move Method to the real owner |
| One change notifies a hand-kept list of consumers | Observer | The existing event emitter |

## Creational

| Pattern | Fits when existing code shows | Refactor toward it with | Skip it when |
|---|---|---|---|
| [Factory Method](https://refactoring.guru/design-patterns/factory-method) | Creation logic mixed into code that uses the product; subclasses need to vary what gets created; instances should be reused instead of rebuilt | Move the constructor call into an overridable instance method on the creator, then override it per creator | No creator hierarchy exists: a creation function is enough |
| [Abstract Factory](https://refactoring.guru/design-patterns/abstract-factory) | Families of products that must match; a class crowded with factory methods | Extract Class on the factory methods, then Extract Interface | There is only one family, or products do not depend on each other |
| [Builder](https://refactoring.guru/design-patterns/builder) | Telescoping constructors; the same build steps give different representations; step-by-step tree construction | Extract the construction steps, then Extract Class | Keyword arguments or a parameter object cover it |
| [Prototype](https://refactoring.guru/design-patterns/prototype) | Copy code that depends on concrete classes; subclasses that exist only as configuration presets | Move the copy logic into the class; replace preset subclasses with preset instances | Objects hold circular references, or the language's copy is enough |
| [Singleton](https://refactoring.guru/design-patterns/singleton) | A shared resource that must have one instance, now built in several places | Replace Constructor with Factory Method returning the stored instance. Changes behavior if instances hold separate state or config: check every construction site first | Almost always prefer passing the instance in: Singleton hides coupling, hurts tests and needs care with threads |

## Structural

| Pattern | Fits when existing code shows | Refactor toward it with | Skip it when |
|---|---|---|---|
| [Adapter](https://refactoring.guru/design-patterns/adapter) | Conversion code around a third-party or legacy interface, spread over callers | Extract Class for the conversions, Extract Interface for what callers need | You own the other class and can change it to fit |
| [Bridge](https://refactoring.guru/design-patterns/bridge) | A class growing along two independent dimensions, such as shape and renderer | Extract Class for one dimension, Move Method, then delegate through a field | The class is cohesive and has a single dimension |
| [Composite](https://refactoring.guru/design-patterns/composite) | Tree-shaped data with callers checking "leaf or group" at each level | Extract Interface over leaf and container, then Replace Conditional with Polymorphism | Leaf and container share too little for an honest common interface |
| [Decorator](https://refactoring.guru/design-patterns/decorator) | Optional behaviors combined through flags or a subclass per combination | Extract Interface, Extract Class per behavior, wrap at composition time | Layer order would matter in surprising ways, or there is one fixed combination |
| [Facade](https://refactoring.guru/design-patterns/facade) | Many callers repeat the same calls into a complex subsystem | Extract Method for the sequence, Move Method into one entry point | It would collect unrelated operations and turn into a god object |
| [Flyweight](https://refactoring.guru/design-patterns/flyweight) | Measured memory pressure from huge numbers of objects with duplicate state | Extract Class for the shared immutable state, Change Value to Reference | Memory is not a measured problem |
| [Proxy](https://refactoring.guru/design-patterns/proxy) | Lazy loading, access checks, caching or logging around one service, repeated by its callers | Extract Interface from the service, move the control code into a class with the same interface | One caller needs it, or added latency matters |

## Behavioral

| Pattern | Fits when existing code shows | Refactor toward it with | Skip it when |
|---|---|---|---|
| [Chain of Responsibility](https://refactoring.guru/design-patterns/chain-of-responsibility) | Ordered checks repeated per handler, or an order that varies at runtime | Extract Method per check, give them one signature, then link them | The sequence is fixed and used once. Check what happens to a request nobody handles |
| [Command](https://refactoring.guru/design-patterns/command) | Operations that are queued, logged, scheduled, undone or bound to several triggers | Replace Method with Method Object, then Extract Interface | A direct call or a callback is enough |
| [Iterator](https://refactoring.guru/design-patterns/iterator) | Bulky traversal code duplicated in callers, or callers that know the collection's internals | Extract Method for the traversal, move it next to the collection | It is a simple list: use the language's own iteration |
| [Mediator](https://refactoring.guru/design-patterns/mediator) | Components that cannot be changed or reused alone because each knows many others | Extract Class for the interactions, replace peer references with one | It would become a god object |
| [Memento](https://refactoring.guru/design-patterns/memento) | Undo or rollback code that reaches into private fields to copy state | Move the snapshot and restore logic into the object that owns the state | Snapshots would be large or frequent, or the state is already immutable |
| [Observer](https://refactoring.guru/design-patterns/observer) | A producer edited every time a new consumer appears | Extract Method for each notification, then replace the direct calls with subscriptions | Consumers are few and fixed, or depend on notification order |
| [State](https://refactoring.guru/design-patterns/state) | Large conditionals on the same status field in several methods, with many or changing states | Replace Type Code with State/Strategy, then Replace Conditional with Polymorphism | Few states that rarely change |
| [Strategy](https://refactoring.guru/design-patterns/strategy) | A large conditional choosing between versions of one algorithm; classes that differ only in one behavior | Extract Method per branch, then Replace Type Code with State/Strategy or a map of functions | A couple of algorithms that rarely change |
| [Template Method](https://refactoring.guru/design-patterns/template-method) | Near-identical algorithms in sibling classes | Form Template Method | No hierarchy exists yet, or there are many steps: pass the differing step as a function |
| [Visitor](https://refactoring.guru/design-patterns/visitor) | Unrelated operations piling up on the classes of a stable structure, such as export on tree nodes | Extract the operation into one class with a distinctly named method per element type (`exportCircle`), then add `accept` | Element types change often: every visitor must change too |

[Null Object](https://refactoring.guru/introduce-null-object) sits outside the main catalog. It replaces repeated null checks with an object whose behavior is the default. Skip it when a missing value must be reported: a silent default would hide the error.

## Patterns that get confused

- **State or Strategy.** Strategy: the caller picks an algorithm, and the variants do not know each other. State: the value changes during the object's life, and states may trigger the move to the next one.
- **Creation function, simple factory, Factory Method, Abstract Factory.** A [creation method](https://refactoring.guru/design-patterns/factory-comparison) only wraps a constructor. A simple factory is one method with one conditional that picks a class. Factory Method relies on subclasses overriding creation, so a static one is not Factory Method. Abstract Factory builds matching families. Stop at the first that solves the problem.
- **Adapter, Decorator, Proxy, Facade.** Adapter changes an interface. Decorator keeps it and adds behavior. Proxy keeps it and controls access. Facade offers a new, simpler one over many classes.
- **Template Method or Strategy.** Template Method varies steps through inheritance, fixed per class. Strategy varies them through composition and can change at runtime.
- **Visitor and overloads.** Most languages choose an overload from the declared type, not the runtime type, so an external `export(shape)` overload picks the wrong method. Visitor's `accept` call exists to fix that ([double dispatch](https://refactoring.guru/design-patterns/visitor-double-dispatch)). Languages with pattern matching on types often need no Visitor.
