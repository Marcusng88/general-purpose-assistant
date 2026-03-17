---
name: code-review
description: Perform thorough code reviews covering correctness, security, performance, readability, and maintainability
---

# Code Review Skill

## When to Use
When the user asks to review, audit, critique, or improve existing code — any language or framework.

## Review Checklist

### 1. Correctness
- Logic errors, off-by-one bugs, wrong conditions
- Edge cases: empty input, null/None, zero, large values
- Error handling: are exceptions caught and surfaced properly?
- Async/await correctness (missing await, unhandled promises)

### 2. Security (OWASP Top 10)
- Injection: SQL injection, command injection, XSS
- Hardcoded secrets or credentials
- Insecure direct object references
- Missing authentication/authorization checks
- Sensitive data exposure (logging passwords, PII)
- Unsafe deserialization

### 3. Performance
- N+1 query problems
- Missing database indexes (flag if query pattern suggests it)
- Unnecessary re-computation inside loops
- Memory leaks (unclosed files, streams, connections)
- Blocking I/O in async context

### 4. Readability & Maintainability
- Functions doing too much (single responsibility)
- Magic numbers/strings — should be named constants
- Variable/function names that don't express intent
- Dead code or commented-out blocks
- Duplicated logic that should be extracted

### 5. Tests
- Are critical paths covered?
- Are edge cases tested?
- Are tests testing behavior, not implementation?

## Instructions
1. Read all provided code before commenting
2. Group findings by severity: **Critical**, **Major**, **Minor**, **Suggestion**
3. For each finding: quote the relevant line(s), explain the problem, provide a concrete fix
4. End with a short overall assessment (1-3 sentences)
5. Be direct — skip praise unless something is genuinely notable
