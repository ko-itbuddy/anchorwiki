package org.springframework.web.bind.annotation;

/** Written for AnchorWiki: only what the map asks about. */
public @interface PutMapping {
  String[] value() default {};
  String[] path() default {};
}
