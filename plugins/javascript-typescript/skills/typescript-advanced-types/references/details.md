# typescript-advanced-types — detailed worked examples

## Advanced Patterns

### Pattern 1: Type-Safe Event Emitter

```typescript
type EventMap = {
  "user:created": { id: string; name: string };
  "user:updated": { id: string };
  "user:deleted": { id: string };
};

class TypedEventEmitter<T extends Record<string, any>> {
  // No prototype: an event named "toString" or "constructor" never finds an inherited member.
  private listeners: {
    [K in keyof T]?: Array<(data: T[K]) => void>;
  } = Object.create(null);

  on<K extends keyof T>(event: K, callback: (data: T[K]) => void): void {
    (this.listeners[event] ??= []).push(callback);
  }

  emit<K extends keyof T>(event: K, data: T[K]): void {
    this.listeners[event]?.forEach((callback) => callback(data));
  }
}

const emitter = new TypedEventEmitter<EventMap>();

emitter.on("user:created", (data) => {
  console.log(data.id, data.name); // Type-safe!
});

emitter.emit("user:created", { id: "1", name: "John" });
// emitter.emit("user:created", { id: "1" });  // Error: missing 'name'
```

### Pattern 2: Type-Safe API Client

```typescript
export {}; // makes this file a module, so the top-level `await` below is allowed

type HTTPMethod = "GET" | "POST" | "PUT" | "DELETE";
type User = { id: string; name: string; email: string };

type EndpointConfig = {
  "/users": {
    GET: { response: User[] };
    POST: { body: { name: string; email: string }; response: User };
  };
  "/users/:id": {
    GET: { params: { id: string }; response: User };
    PUT: { params: { id: string }; body: Partial<User>; response: User };
    DELETE: { params: { id: string }; response: void };
  };
};

type ExtractResponse<T> = T extends { response: infer R } ? R : never;

// `params` and `body` as the endpoint declares them: required, optional or absent.
// Each endpoint describes one set of options, not a union of alternatives.
type RequestOptions<E> = Pick<E, keyof E & ("params" | "body")>;

type RequestArgs<E> = [keyof RequestOptions<E>] extends [never]
  ? []
  : {} extends RequestOptions<E>
    ? [options?: RequestOptions<E>]
    : [options: RequestOptions<E>];

// True when T is a union of two or more members ("/a" | "/b").
type IsUnion<T, U = T> = T extends unknown ? ([U] extends [T] ? false : true) : never;
// T itself when it is a single literal, never otherwise: a union cannot be passed.
type NoUnion<T> = [IsUnion<T>] extends [false] ? T : never;

// Each endpoint declares only some of the HTTP methods, nothing else.
type EndpointSpec = { params?: unknown; body?: unknown; response: unknown };
type EndpointMap = Record<string, Partial<Record<HTTPMethod, EndpointSpec>>>;

class APIClient<Config extends EndpointMap> {
  async request<
    Path extends keyof Config & string,
    Method extends keyof Config[Path] & HTTPMethod,
  >(
    path: Path & NoUnion<Path>,
    method: Method & NoUnion<Method>,
    // NonNullable: a method declared as optional (`GET?: ...`) keeps its options.
    ...[options]: RequestArgs<NonNullable<Config[Path][Method]>>
  ): Promise<ExtractResponse<Config[Path][Method]>> {
    // Implementation here
    return {} as any;
  }
}

const api = new APIClient<EndpointConfig>();

// Type-safe API calls
const users = await api.request("/users", "GET");
// Type: User[]

const newUser = await api.request("/users", "POST", {
  body: { name: "John", email: "john@example.com" },
});
// Type: User

const user = await api.request("/users/:id", "GET", {
  params: { id: "123" },
});
// Type: User
```

### Pattern 3: Builder Pattern with Type Safety

```typescript
// Same helpers as Pattern 2: a union of keys is rejected.
type IsUnion<T, U = T> = T extends unknown ? ([U] extends [T] ? false : true) : never;
type NoUnion<T> = [IsUnion<T>] extends [false] ? T : never;

type RequiredKeys<T> = {
  [K in keyof T]-?: {} extends Pick<T, K> ? never : K;
}[keyof T];

class Builder<T, S extends Partial<T> = {}> {
  private constructor(private readonly state: S) {}

  // The only way in: the state starts empty, whatever T is. A union T (a discriminated union,
  // say) is rejected: `RequiredKeys` would only see the keys common to every member. The
  // extra argument is typed `never`, so no value can satisfy it.
  static create<T>(
    ..._unionCheck: [IsUnion<T>] extends [false] ? [] : [T_must_not_be_a_union: never]
  ): Builder<T, {}> {
    return new Builder<T, {}>({});
  }

  // `key` must be one literal key: a union would claim a field that was not set.
  set<K extends keyof T>(key: K & NoUnion<K>, value: T[K]): Builder<T, S & Pick<T, K>> {
    return new Builder<T, S & Pick<T, K>>({
      ...this.state,
      [key]: value,
    } as S & Pick<T, K>);
  }

  build(this: [RequiredKeys<T>] extends [keyof S] ? this : never): T {
    return this.state as unknown as T;
  }
}

interface User {
  id: string;
  name: string;
  email: string;
  age?: number;
}

const builder = Builder.create<User>();

const user = builder
  .set("id", "1")
  .set("name", "John")
  .set("email", "john@example.com")
  .build(); // OK: all required fields set

// const incomplete = builder
//   .set("id", "1")
//   .build();  // Error: missing required fields
// new Builder<User, User>();  // Error: the constructor is private, use Builder.create
```

### Pattern 4: Deep Readonly/Partial

```typescript
// The condition is on a naked type parameter (`V`), so it distributes over unions: an optional
// property is `X | undefined`, and each member is handled on its own.
// Properties that hold a function or a constructor (`Function` covers both) are kept as they are.
// Use both types on object types: these rules are for the properties of `T`, not for `T` itself.
type DeepReadonly<T> = { readonly [P in keyof T]: DeepReadonlyValue<T[P]> };
type DeepReadonlyValue<V> = V extends Function
  ? V
  : V extends object
    ? DeepReadonly<V>
    : V;

// Array and tuple properties are mapped without `?`: elements stay present, tuples keep their length.
type DeepPartial<T> = { [P in keyof T]?: DeepPartialValue<T[P]> };
type DeepPartialValue<V> = V extends Function
  ? V
  : V extends readonly unknown[]
    ? { [I in keyof V]: DeepPartialValue<V[I]> }
    : V extends object
      ? DeepPartial<V>
      : V;

interface Config {
  server: {
    host: string;
    port: number;
    ssl: {
      enabled: boolean;
      cert: string;
    };
  };
  database: {
    url: string;
    pool: {
      min: number;
      max: number;
    };
  };
  cache?: { ttl: number; hosts: string[] }; // optional properties are handled too
}

type ReadonlyConfig = DeepReadonly<Config>;
// All nested properties are readonly, also inside `cache` when it is present

type PartialConfig = DeepPartial<Config>;
// All nested properties are optional, also inside `cache`
```

### Pattern 5: Type-Safe Form Validation

```typescript
type ValidationRule<T> = {
  validate: (value: T) => boolean;
  message: string;
};

type FieldValidation<T> = {
  [K in keyof T]?: ValidationRule<T[K]>[];
};

type ValidationErrors<T> = {
  [K in keyof T]?: string[];
};

class FormValidator<T extends Record<string, any>> {
  constructor(private rules: FieldValidation<T>) {}

  validate(data: T): ValidationErrors<T> | null {
    const errors: ValidationErrors<T> = {};
    let hasErrors = false;

    for (const key in this.rules) {
      const fieldRules = this.rules[key];
      const value = data[key];

      if (fieldRules) {
        const fieldErrors: string[] = [];

        for (const rule of fieldRules) {
          if (!rule.validate(value)) {
            fieldErrors.push(rule.message);
          }
        }

        if (fieldErrors.length > 0) {
          errors[key] = fieldErrors;
          hasErrors = true;
        }
      }
    }

    return hasErrors ? errors : null;
  }
}

interface LoginForm {
  email: string;
  password: string;
}

const validator = new FormValidator<LoginForm>({
  email: [
    {
      validate: (v) => v.includes("@"),
      message: "Email must contain @",
    },
    {
      validate: (v) => v.length > 0,
      message: "Email is required",
    },
  ],
  password: [
    {
      validate: (v) => v.length >= 8,
      message: "Password must be at least 8 characters",
    },
  ],
});

const errors = validator.validate({
  email: "invalid",
  password: "short",
});
// Type: { email?: string[]; password?: string[]; } | null
```

### Pattern 6: Discriminated Unions

```typescript
type Success<T> = {
  status: "success";
  data: T;
};

type AsyncError = {
  status: "error";
  error: string;
};

type Loading = {
  status: "loading";
};

type AsyncState<T> = Success<T> | AsyncError | Loading;

function handleState<T>(state: AsyncState<T>): void {
  switch (state.status) {
    case "success":
      console.log(state.data); // Type: T
      break;
    case "error":
      console.log(state.error); // Type: string
      break;
    case "loading":
      console.log("Loading...");
      break;
  }
}

// Type-safe state machine
type State =
  | { type: "idle" }
  | { type: "fetching"; requestId: string }
  | { type: "success"; data: any }
  | { type: "error"; error: Error };

type StateEvent =
  | { type: "FETCH"; requestId: string }
  | { type: "SUCCESS"; data: any }
  | { type: "ERROR"; error: Error }
  | { type: "RESET" };

function reducer(state: State, event: StateEvent): State {
  switch (state.type) {
    case "idle":
      return event.type === "FETCH"
        ? { type: "fetching", requestId: event.requestId }
        : state;
    case "fetching":
      if (event.type === "SUCCESS") {
        return { type: "success", data: event.data };
      }
      if (event.type === "ERROR") {
        return { type: "error", error: event.error };
      }
      return state;
    case "success":
    case "error":
      return event.type === "RESET" ? { type: "idle" } : state;
  }
}
```

## Type Inference Techniques

### 1. Infer Keyword

```typescript
// Extract array element type
type ElementType<T> = T extends (infer U)[] ? U : never;

type NumArray = number[];
type Num = ElementType<NumArray>; // number

// Extract promise type
type PromiseType<T> = T extends Promise<infer U> ? U : never;

type AsyncNum = PromiseType<Promise<number>>; // number

// Extract function parameters
type InferParameters<T> = T extends (...args: infer P) => unknown ? P : never;

function foo(a: string, b: number) {}
type FooParams = InferParameters<typeof foo>; // [string, number]
```

### 2. Type Guards

```typescript
function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isArrayOf<T>(
  value: unknown,
  guard: (item: unknown) => item is T,
): value is T[] {
  return Array.isArray(value) && value.every(guard);
}

const data: unknown = ["a", "b", "c"];

if (isArrayOf(data, isString)) {
  data.forEach((s) => s.toUpperCase()); // Type: string[]
}
```

### 3. Assertion Functions

```typescript
function assertIsString(value: unknown): asserts value is string {
  if (typeof value !== "string") {
    throw new Error("Not a string");
  }
}

function processValue(value: unknown) {
  assertIsString(value);
  // value is now typed as string
  console.log(value.toUpperCase());
}
```

## More Conditional and Template Literal Types

**Nested Conditions:**

```typescript
type TypeName<T> = T extends string
  ? "string"
  : T extends number
    ? "number"
    : T extends boolean
      ? "boolean"
      : T extends undefined
        ? "undefined"
        : T extends Function
          ? "function"
          : "object";

type T1 = TypeName<string>; // "string"
type T2 = TypeName<() => void>; // "function"
```

**Path Building:**

```typescript
type Path<T> = T extends object
  ? {
      [K in keyof T]: K extends string ? `${K}` | `${K}.${Path<T[K]>}` : never;
    }[keyof T]
  : never;

interface Config {
  server: {
    host: string;
    port: number;
  };
  database: {
    url: string;
  };
}

type ConfigPath = Path<Config>;
// Type: "server" | "database" | "server.host" | "server.port" | "database.url"
```

## Type Testing

```typescript
// True only when T and U are the same type. A plain `T extends U` check would let `any` pass.
type AssertEqual<T, U> =
  (<G>() => G extends T ? 1 : 2) extends (<G>() => G extends U ? 1 : 2) ? true : false;

// Fails to compile unless T is the type `true`
type Expect<T extends true> = T;
type Not<T extends boolean> = T extends true ? false : true;

type Test1 = Expect<AssertEqual<string, string>>;
type Test2 = Expect<Not<AssertEqual<string, number>>>;
type Test3 = Expect<Not<AssertEqual<string | number, string>>>;

// Expect error: the assertion is false, so the compiler must reject it
// @ts-expect-error Expect only accepts `true`
type ShouldError = Expect<AssertEqual<string, number>>;
// @ts-expect-error `any` is not `string`
type AnyIsNotString = Expect<AssertEqual<any, string>>;
```
