package cn.pickbuddy;

import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.*;
import org.springframework.boot.autoconfigure.security.servlet.UserDetailsServiceAutoConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.crypto.argon2.Argon2PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.web.servlet.config.annotation.*;

@SpringBootApplication(exclude = UserDetailsServiceAutoConfiguration.class)
@EnableScheduling
public class MarketApplication implements WebMvcConfigurer {

  public static void main(String[] args) {
    SpringApplication.run(MarketApplication.class, args);
  }

  @Bean
  Argon2PasswordEncoder passwords() {
    return Argon2PasswordEncoder.defaultsForSpringSecurity_v5_8();
  }

  @Bean
  SecurityFilterChain security(HttpSecurity http, Access access) throws Exception {
    return http
      .csrf(c -> c.disable())
      .sessionManagement(c ->
        c.sessionCreationPolicy(org.springframework.security.config.http.SessionCreationPolicy.STATELESS)
      )
      .addFilterAfter(access, org.springframework.security.web.context.SecurityContextHolderFilter.class)
      .authorizeHttpRequests(a ->
        a
          .dispatcherTypeMatchers(jakarta.servlet.DispatcherType.ASYNC)
          .permitAll()
          .requestMatchers("/api/admin/tickets", "/api/admin/tickets/*")
          .hasAnyRole("ADMIN","SUPPORT","REVIEWER","PUBLISHER","AUDITOR")
          .requestMatchers("/api/admin/**")
          .hasRole("ADMIN")
          .requestMatchers("/internal/**")
          .hasRole("SERVICE")
          .requestMatchers(
            org.springframework.http.HttpMethod.GET,
            "/api/listings/**",
            "/api/shops/**",
            "/api/campaigns/**",
            "/api/community/feed",
            "/api/community/hot",
            "/api/community/hot/*",
            "/api/community/posts/*",
            "/api/me",
            "/api/health",
            "/api/shopping-mode"
          )
          .permitAll()
          .requestMatchers("/api/auth/**", "/error", "/", "/index.html", "/assets/**", "/favicon*")
          .permitAll()
          .anyRequest()
          .authenticated()
      )
      .exceptionHandling(e -> e.authenticationEntryPoint((r, s, x) -> s.sendError(401)))
      .build();
  }

  @Bean
  org.springframework.boot.web.servlet.FilterRegistrationBean<Access> accessFilter(Access access) {
    var f = new org.springframework.boot.web.servlet.FilterRegistrationBean<>(access);
    f.setEnabled(false);
    return f;
  }
}
