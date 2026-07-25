## analyse personal garmin data

I have pulled all my data from my Garmin (in the data/ folder). Do not open the files as they are very big, but refer to @README.md and/or the code to understand what data there is. I want to do comprehensive analysis and predictive models for my running data.

Do research on running science for each analysis algorithm, predictive, and planning model to be developed so that the methods and models are grounded. Open to using machine learning models, but may not be suitable for AI models for now since it is just personal data (which may not be enough to train an AI model).

The broad analysis topics suggested will help to get a deeper understanding of the runner, which can then be used to develop better predictive models for runner performance, and training plan models to help the runner achieve their goals.

The development of each aspect should follow coding best practices and be modular for future expansion.


## broad analysis topics
- what factors affect my running performance for each run?
    - factors can include wellness factors leading up to the run, duration between physical activities, or any other relevant data
    - performance should be accurately judges based on pace and heart rate, with other measures such as elevation and temperature taken into consideration to calibrate the performance more accurately
    - how much impact does each factor have?
- what running trends do i display when i do each run?
    - based on the breakdown of my activity streams, are there any trends in the way i run?
    - what type of runner am i?
- how do my run efforts fluctuate and how have i improved over time?
    - develop useful metrics to capture my progression as a runner
- open to any other analysis / exploratory questions based on the data available, that can help me to understand myself better as a runner, and set the stage to answer how i can improve as a runner


## predictions
- predict current race pace and/or timing at 5km, 10km, 21.1km, 42km
    - include optimized race splits per km to achieve that average pace or overall timing
- predict potential race pace and/or timing at a specified distance on a specified date, if the recent week/month's training continues
- predict the effect on pace and heart rate for a specified distance after a specified break from running


## training plan generation
generate training plans with one or more of the following goals:
- lower heart rate (optional specification of desired avg HR at desired pace at desired distance)
- higher VO2max
- distance or time target (consecutive distance or time without stopping)
- speed target (average speed, must be specified together with either time or distance)

optional user specifications to indicate:
- date to achieve the goal
- preferred number of days to train per week (and which days, and how much time can be spared for training for each day)
- days / weeks where there will be no runs

user specs and goals should be able to be modified at any time, and the plan should adapt accordingly

plan mechanics:
- the plan should be generated dynamically, based on progress and recent wellness data (analysed above), but an overview of the progression should be provided to the user
    - the dynamic aspect can be upon running of a certain script for now, deployment will be handled at a later stage
- the plan for each running day should include the pace, distance / time, and type of run (eg interval)
- if possible, provide the user with more than 1 option for that day, so the user can choose depending on how they feel at that current moment as well
- the plan should include checkpoint runs with predicted paces/timings/hr for certain distances along the way, so the runner can verify that the plan is working
- the plan should be grounded based on the analysis above, and will be unique for each runner based on their data
    - it should also be grounded in running science