/**
 * @file compounds.h
 * @brief Compound fixture.
 *
 * @satisfies REQ-C-3
 */

/**
 * @defgroup tracing_apis Tracing APIs
 * @brief Tracing hooks.
 *
 * @satisfies REQ-C-1
 * @{
 */

/**
 * @brief A notifier of power state changes.
 *
 * @satisfies REQ-C-2
 */
struct pm_notifier {
	/** Called on a state change. */
	void (*state_entry)(int state);
};

/**
 * @brief Trace a thread switch.
 *
 * @satisfies REQ-C-1
 */
void sys_trace_thread_switched_in(void);

/** @} */

/**
 * @addtogroup tracing_apis
 * @{
 *
 * @satisfies REQ-C-4
 */

/** @} */

/**
 * @brief Not annotated: must not become a need.
 */
struct plain {
	/** A member. */
	int x;
};
