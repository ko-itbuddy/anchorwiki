// Written for Gungye Wiki: only the names the map asks about, so that calls to these
// libraries resolve without installing them. Everything else of a library stays unknown.
declare module 'axios' {
  export interface AxiosInstance {
    (first: any, config?: any): Promise<any>;
    request(config: any): Promise<any>;
    get(url: any, config?: any): Promise<any>;
    delete(url: any, config?: any): Promise<any>;
    head(url: any, config?: any): Promise<any>;
    options(url: any, config?: any): Promise<any>;
    post(url: any, data?: any, config?: any): Promise<any>;
    put(url: any, data?: any, config?: any): Promise<any>;
    patch(url: any, data?: any, config?: any): Promise<any>;
    defaults: any;
    interceptors: any;
  }
  export interface AxiosStatic extends AxiosInstance {
    create(config?: any): AxiosInstance;
  }
  export type AxiosRequestConfig = any;
  export type AxiosResponse<T = any> = any;
  export type AxiosError<T = any> = any;
  const axios: AxiosStatic;
  export default axios;
}
declare module '@angular/common/http' {
  export class HttpClient {
    request(first: any, url?: any, options?: any): any;
    get<T = any>(url: any, options?: any): any;
    delete<T = any>(url: any, options?: any): any;
    head<T = any>(url: any, options?: any): any;
    options<T = any>(url: any, options?: any): any;
    post<T = any>(url: any, body?: any, options?: any): any;
    put<T = any>(url: any, body?: any, options?: any): any;
    patch<T = any>(url: any, body?: any, options?: any): any;
  }
}
declare module '@angular/core' {
  export function inject<T>(token: abstract new (...args: any[]) => T, options?: any): T;
}
