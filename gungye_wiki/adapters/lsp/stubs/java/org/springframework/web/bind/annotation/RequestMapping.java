package org.springframework.web.bind.annotation;

/** Written for Gungye Wiki: only what the map asks about. */
public @interface RequestMapping {
  String[] value() default {};
  String[] path() default {};
  RequestMethod[] method() default {};
}
