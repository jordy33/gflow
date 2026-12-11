@e2e @e2e_auth
Feature: The Storyboard Studio chat, driven from its composer
  Flow's Storyboard Studio is an agent chat panel on the project page. The reply renders
  as `flow-a2ui-message-renderer` inside `.agent-row` within `flow-agent-panel`, with the
  "Show thinking" chip as a sibling; the composer and its send control live outside the
  panel. The panel is built here from the DOM measured on flow.google.com (2026-12-11) in
  a real browser: no account, no credits.

  Scenario: A sent turn's reply is read once it settles
    Given a Storyboard Studio whose session holds one reply "Plan listo."
    When the driver sends "Write the storyboard, generate no images yet." and waits 15 seconds
    Then the turn was sent, complete, and the reply is "Shot 1: playa al amanecer. Shot 2: coro."

  Scenario: Reading the session sends nothing
    Given a Storyboard Studio whose session holds one reply "Plan listo."
    When the driver reads the session
    Then the turn was not sent and the reply is "Plan listo."

  Scenario: A turn the agent does not answer comes back incomplete with no reply
    Given a Storyboard Studio whose session holds one reply "Plan listo."
    And the agent will not answer
    When the driver sends "Write the storyboard, generate no images yet." and waits 2 seconds
    Then the turn was sent and incomplete, and no reply came back
