// Written for Gungye Wiki: the names of Angular that let its language server read a template
// without the package. Everything else of Angular stays unknown.
export interface Type<T> extends Function { new (...args: any[]): T; }
export declare const Component: any;
export declare const Directive: any;
export declare const Injectable: any;
export declare const NgModule: any;
export declare const Pipe: any;
export declare const Input: any;
export declare const Output: any;
export declare const ViewChild: any;
export declare const HostListener: any;
export interface OnInit { ngOnInit(): void; }
export interface OnDestroy { ngOnDestroy(): void; }
export type Signal<T> = () => T;
export interface WritableSignal<T> extends Signal<T> { set(value: T): void; update(change: (value: T) => T): void; }
export declare function signal<T>(value: T, options?: any): WritableSignal<T>;
export declare function computed<T>(read: () => T, options?: any): Signal<T>;
export declare function inject<T>(token: abstract new (...args: any[]) => T, options?: any): T;
export declare class EventEmitter<T = any> { emit(value?: T): void; subscribe(next: any): any; }
