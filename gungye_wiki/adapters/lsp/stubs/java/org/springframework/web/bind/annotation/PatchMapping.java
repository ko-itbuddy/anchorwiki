package org.springframework.web.bind.annotation;

/** Written for Gungye Wiki: only what the map asks about. */
public @interface PatchMapping {
  String[] value() default {};
  String[] path() default {};
}
