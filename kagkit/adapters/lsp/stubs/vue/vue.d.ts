// The few names of Vue that lead a use in a template to where it is declared. Vue itself is not there.
declare module 'vue' {
  export function defineProps<T>(declared?: T): Readonly<T>;
  export function defineEmits<T>(declared?: T): any;
  export function withDefaults<T, D>(props: T, defaults: D): T;
  export function defineComponent<E, P>(options: { __typeEmits?: E; __typeProps?: P }): new () => { $props: P };
  const mark: unique symbol;
  export interface Ref<T = any> { value: T; [mark]: true }  // a binding that is none gets `.value` around it
  export interface ComponentPublicInstance {}
  export interface GlobalComponents {}
  export interface GlobalDirectives {}
}
