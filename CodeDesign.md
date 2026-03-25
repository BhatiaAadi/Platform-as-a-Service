## App
The app will have 4 aretefacts
Models (LLM/Cloud APIs), Tools, Services, Agents

Now, the app will have thus 4 folders.
One with Model/. Tool/ Services/ and Agents/

Now, there will be one baseclass for each i.e. for the uniformity for all of them.
And then there will be multiple agents/tools,etc as needed in them that follows the baseclass.

Now, after that each aretefact will be like one docker image, tool will be another and so on. 

Now, there will be a docker-compose.yml file which will in a sense have like this instance of docker will be this agent say classficatino agent and another instance of this will  have like a variable that says this agent image will be for reposnse generation agent like that. similar for tools, models, etc.

Now, there will be an orchestrator agent that will be in orchestarator.py that will have the main logic and will in a sense have the langgraph logic. This will also be another docker image called orchestrator. 

Make sure that thus the orchestrator image is the main entry point.

Each docker container's will have ports and all exposed as needed. The platform will let you know for that. The agents can use a2a to communicate between them. Each tool image can have like an MCP server that will talk to each other like that.
There will be a config file so that the platform knows what all agents and all are needed. As well like the end points that would be there

One thing to note is that the docker image and all will be done by the platform make sure that everything is in order for that to happen.
The only restriction is that the code will work on python3.11-slim image

Since the app is more for demo only. So, need for real life integeration and all. Have a webpage that like works and then I interact with it to like put a dummy email and then in response it will display what all happened and then like a trace of what all tools and models were called. So, basically the webpage will in a sense send it to the orchestrator's api and then orchestrtor will talk to agents,etc, etc and then like do the necessary

## Platform
Now the main job of platform is to deploy the each instance of agent, etc as needed. There will be a UI where the use will give all the images as well as the config file that what all agent instiances are needed and if a docker file is called with what instance of the agent like that. And in the UI i will say which machine it will get deployed and then like i put the port number for each instance like that. Make the UI as minimilistic simple and clean. Use react with minimal overhead and all whatever you feel is the easiest

The platform will then deploy all the instances as needed with the ports and all as specified and the agents/tools/orchestator and all will thus run on the platform.

The platform will communicate with other parts of the platforms as well as with the app throught Kafka.

Now, make sure that docker image and all is build and like port and all is exposed properly. Platform will make sure of that.

These are the things that proff wants in my codebase for platform. So, make sure that it is also there in like module wise: 

Part I: Foundation and Repository Structure
Focus: Establishing the structural blueprint and reproducible base environments.
• Initialize the modular repository structure: inboxpilot/, services/, scripts/, a2a/.
• Define core data schemas (inboxpilot/models.py, inboxpilot/state.py) using Pydantic.
• Centralize system parameters in config.yaml.

Part II: Infrastructure and Agent Runtimes
Focus: Provisioning the environment, defining discrete tools, and bootstrapping agent logic.
• Provision and configure the target Linux server.
• Develop discrete, modular tools in inboxpilot/tools/ (e.g., calendar, imap, search) as isolated,
testable Python modules.
• Develop individual agent logic blueprints in inboxpilot/agents/ (classify, fetch, respond) using
LangGraph bindings.

Part III: Build, Package, Deploy and Test
Focus: Component isolation and local validation.
• Deploy agents locally as isolated endpoints
• Test individual agent APIs (FastAPI/sockets) to verify they process structured inputs and execute tools
correctly before overarching orchestration.

Part IV: Orchestration, Master Node and Communications
Focus: System bootstrapping and inter-agent networking.
• Configure the decentralized a2a network handlers  and integrate Kafka for
event routing and state synchronization.
• Define the entire system topology, execution constraints, and networking fabric in a root
docker-compose.yml.
• Execute the final system bootstrap: docker-compose up --build


The modules should be there. what the functinos should be done and all is not to be followed striclty but just very loosely since that is pretty outdated.

Make sure that the code is simple and concise. Do not put too much comments and all. Only put comments when you feel that the person would not understand the logic of that part easily.
Make sure to not use any dummy fallbacks and all. I would rather spent time debugging actual errors than assuming everythign is correct.
No need to write test scripts.
Keep the code simple and neat.

I should have just one file i.e. run.sh that i would like run to turn on the platform and then the UI will ask like for the .zip file. The i will uplod the code as .zip file and then UI will ask to config each agent and tool. For the time being assume there is only one machine. So the only thing it needs is just a port number to run that instance.  
