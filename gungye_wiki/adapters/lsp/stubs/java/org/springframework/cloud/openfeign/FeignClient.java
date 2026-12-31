package org.springframework.cloud.openfeign;

/** Written for Gungye Wiki: only what the map asks about. */
public @interface FeignClient {
  String value() default "";
  String name() default "";
  String url() default "";
  String path() default "";
}
